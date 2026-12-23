#include "windows.hpp"
#include <llvm/Analysis/ValueTracking.h>
#include <llvm/Config/llvm-config.h>
#include <llvm/IR/CFG.h>
#include <llvm/IR/IntrinsicInst.h>
#include <llvm/Support/ErrorHandling.h>
#include <algorithm>
#include <limits>

namespace stx_boot {
namespace {
using namespace stx_priroda::dispatch;
using llvm::Instruction;
using llvm::Value;
using stx_priroda::Architecture;
constexpr Architecture target=Architecture::arm64;

[[nodiscard]] Bank bank(const Value& value) {
    const llvm::Type& type=*value.getType();
    if (type.isIntegerTy() || type.isPointerTy()) return Bank::integer;
    if (type.isVectorTy() || type.isFloatingPointTy()) return Bank::vector;
    return Bank::unknown;
}

[[nodiscard]] Service transform(const Instruction& op) {
    switch (op.getOpcode()) {
    case Instruction::Mul:
    case Instruction::FMul: return Service{Lane::product,3U,0U,0U};
    case Instruction::UDiv:
    case Instruction::SDiv:
    case Instruction::URem:
    case Instruction::SRem:
    case Instruction::FDiv: return Service{Lane::product,12U,0U,0U};
    default: return Service{};
    }
}

[[nodiscard]] Op transfer(Instruction& instruction,llvm::Type* type,
                          const llvm::DataLayout& layout,const bool store) {
    const llvm::TypeSize size=layout.getTypeStoreSize(type);
    if (size.isScalable()) return Op{&instruction};
    const Cost bytes=size.getFixedValue();
    if (!bytes || bytes>Cost{maximum_delay}*16U) return Op{&instruction};
    const Index lines=static_cast<Index>(1U+(bytes-1U)/64U);
    const Index charge=store?lines:4U*lines;
    const Index padding=store?0U:lines;
    const Kind kind=store?Kind::store:Kind::load;
    return Op{&instruction,kind,Service{Lane::memory,charge,padding,0U}};
}

[[nodiscard]] bool chain(const Op& first,const Op& next) {
    if (first.kind!=Kind::arithmetic || next.kind!=Kind::arithmetic) return false;
    const Instruction& op=*first.instruction;
    const bool private_value=op.hasOneUse() && *op.user_begin()==next.instruction;
    return private_value;
}
} // namespace

bool movable(const Instruction& op) {
    if (!(op.isBinaryOp() || op.isCast() || llvm::isa<llvm::CmpInst,llvm::GetElementPtrInst,
          llvm::SelectInst,llvm::ExtractValueInst,llvm::InsertValueInst,
          llvm::ExtractElementInst,llvm::InsertElementInst,llvm::ShuffleVectorInst>(op))) return false;
    const bool safe=!op.mayReadOrWriteMemory() && !op.mayHaveSideEffects() &&
                    llvm::isSafeToSpeculativelyExecute(&op);
    return safe;
}

Op describe(Instruction& instruction,const llvm::DataLayout& layout) {
    if (llvm::LoadInst* load=llvm::dyn_cast<llvm::LoadInst>(&instruction)) {
        if ((*load).isSimple()) return transfer(instruction,(*load).getType(),layout,false);
    } else if (llvm::StoreInst* store=llvm::dyn_cast<llvm::StoreInst>(&instruction)) {
        if ((*store).isSimple()) return transfer(instruction,(*(*store).getValueOperand()).getType(),layout,true);
    } else if (llvm::CallInst* call=llvm::dyn_cast<llvm::CallInst>(&instruction)) {
        const llvm::Function* child=(*call).getCalledFunction();
        if (child && !(*child).isIntrinsic() && !(*call).isInlineAsm() && !(*call).isTailCall() &&
            !(*call).isConvergent() && !(*call).hasOperandBundles() && !(*call).doesNotReturn() &&
            !(*call).hasFnAttr(llvm::Attribute::ReturnsTwice) && (*call).doesNotThrow())
            return Op{&instruction,Kind::call};
    } else if (movable(instruction)) {
        return Op{&instruction,Kind::arithmetic,transform(instruction)};
    }
    return Op{&instruction};
}

// A pure value needed exclusively in one branch may be computed at
// that branch's entry. Require one incoming edge, no PHI use and no
// exceptional entry. No operation is introduced on an unobserved path.
void sink(llvm::Function& function,Sinking& totals) {
    std::vector<Instruction*> candidates{};
    for (llvm::BasicBlock& block : function) {
        if (block.isEHPad() || block.hasAddressTaken()) continue;
#if LLVM_VERSION_MAJOR >= 23
        const llvm::CondBrInst* br=llvm::dyn_cast<llvm::CondBrInst>(block.getTerminator());
        if (!br) continue;
#else
        const llvm::BranchInst* br=llvm::dyn_cast<llvm::BranchInst>(block.getTerminator());
        if (!br || (*br).getNumSuccessors()!=2U) continue;
#endif
        ++totals.branches;
        candidates.clear();
        for (Instruction& op : block) {
            if (op.hasOneUse() && movable(op)) candidates.push_back(&op);
        }
        const Cost before=totals.delayed;
        for (std::size_t k=candidates.size();k!=0U;--k) {
            Instruction& op=*candidates[k-1U];
            Instruction* user=llvm::dyn_cast<Instruction>(*op.user_begin());
            if (!user || llvm::isa<llvm::PHINode>(*user)) continue;
            llvm::BasicBlock* to=(*user).getParent();
            if (to==&block || to==&function.getEntryBlock() || (*to).isEHPad() ||
                (*to).hasAddressTaken() || (*to).getSinglePredecessor()!=&block) continue;
            if ((*br).getSuccessor(0U)!=to && (*br).getSuccessor(1U)!=to) continue;
            const llvm::BasicBlock::iterator at=(*to).getFirstInsertionPt();
            if (at==(*to).end()) continue;
            op.moveBefore(*to,at);
            ++totals.delayed;
        }
        totals.blocks+=static_cast<Cost>(before!=totals.delayed);
    }
}

void Windows::partition(const std::span<Op> block,const Phase phase) {
    jobs_.clear();
    rows_.clear();
    owner_.resize(block.size());
    Index calls=0U;
    for (Index k=0U;k<block.size();++k) {
        const Service& s=block[k].service;
        if (k && phase==Phase::anchors && chain(block[k-1U],block[k])) {
            jobs_.back().last=k+1U;
            Service& combined=rows_.back().service;
            combined.minimum+=s.minimum;
            combined.demand=std::max(combined.demand,s.demand);
            if (s.lane==Lane::product) combined.lane=Lane::product;
        } else {
            jobs_.push_back(Group{k,k+1U,0U,absent,calls});
            rows_.push_back(ReadyRow{s});
        }
        owner_[k]=static_cast<Index>(jobs_.size()-1U);
        calls+=static_cast<Index>(block[k].kind==Kind::call);
    }
}

void Windows::edge(const Index from,const Index to,const bool wait) {
    if (from==absent || from==to) return;
    if (from>to || edges_.size()>=edge_limit) llvm::report_fatal_error("invalid region edge");
    const Index id=static_cast<Index>(edges_.size());
    edges_.push_back(Edge{to,jobs_[from].head,wait});
    jobs_[from].head=id;
    ++jobs_[to].dependencies;
}

void Windows::index(const std::span<Op> block,const Index operands,const Phase phase) {
    const Index n=static_cast<Index>(jobs_.size());
    edges_.clear();
    definitions_.clear();
    loads_.clear();
    ledger_.reset(target,n,operands+static_cast<Index>(block.size()));
    for (Index i=0;i<block.size();++i) {
        const Instruction& op=*block[i].instruction;
        if ((*op.getType()).isVoidTy()) continue;
        const Index job=owner_[i];
        const Version value=ledger_.define(Site{job},bank(op));
        definitions_.try_emplace(&op,Identity{job,value});
    }
    Index last_write=absent;
    for (Index i=0;i<block.size();++i) {
        const Op& item=block[i];
        const Instruction& op=*item.instruction;
        const Index job=owner_[i];
        for (const llvm::Use& arg : op.operands()) {
            const Value* value=arg.get();
            if (!llvm::isa<Instruction,llvm::Argument>(value)) continue;
            llvm::DenseMap<const Value*,Identity>::iterator it=definitions_.find(value);
            if (it==definitions_.end()) {
                const Version id=ledger_.incoming(bank(*value));
                it=definitions_.try_emplace(value,Identity{absent,id}).first;
            }
            const Identity ref=(*it).second;
            if (ref.group==job) continue;
            edge(ref.group,job,true);
            ledger_.read(Site{job},ref.value);
        }
        if (!(*op.getType()).isVoidTy()) {
            for (const llvm::User* user : op.users()) {
                if (definitions_.contains(user)) continue;
                // Void users also count as downstream consumers. The
                // extra retention is conservative if one is local.
                ledger_.retain(definitions_.lookup(&op).value);
                break;
            }
        }
        if (item.kind==Kind::arithmetic) continue;
        // The outer level preserves the whole order of effects. Inside
        // a call-free interval only ordinary reads may pass each other.
        edge(last_write,job,true);
        if (phase==Phase::stalls && item.kind==Kind::load) {
            loads_.push_back(job);
        } else {
            for (const Index load : loads_) edge(load,job,true);
            loads_.clear();
            last_write=job;
        }
    }
    ledger_.start();
}

Exposure Windows::schedule(Metrics& totals) {
    Ready clock(target,rows_);
    const Index n=static_cast<Index>(rows_.size());
    ready_.clear();
    order_.clear();
    for (Index k=n;k!=0U;--k) {
        const Index site=k-1U;
        for (Index j=jobs_[site].head;j!=absent;j=edges_[j].next) {
            if (edges_[j].completion) clock.follow(Site{site},Site{edges_[j].target});
        }
        if (!jobs_[site].dependencies) ready_.push_back(site);
    }
    Index high=0U;
    while (!ready_.empty()) {
        const Index first=ready_.front();
        Priority best=clock.price(Candidate{Site{first},ledger_.opens_excess(Site{first}),false});
        Index take=0U;
        totals.choices+=static_cast<Cost>(ready_.size()>1U);
        for (Index p=1U;p<ready_.size();++p) {
            const Site other{ready_[p]};
            const Priority offer=clock.price(Candidate{other,ledger_.opens_excess(other),false});
            if (offer.before(best)) {
                best=offer;
                take=p;
            }
        }
        ready_[take]=ready_.back();
        ready_.pop_back();
        const Site winner=best.site;
        order_.push_back(winner.index);
        const Dates done=clock.issue(winner);
        ledger_.issue(winner,clock.launched());
        high=std::max(high,rows_[winner.index].service.demand);
        for (Index j=jobs_[winner.index].head;j!=absent;j=edges_[j].next) {
            const Site child{edges_[j].target};
            if (edges_[j].completion) clock.release(child,done);
            if (!--jobs_[child.index].dependencies) ready_.push_back(child.index);
        }
    }
    if (order_.size()!=n) llvm::report_fatal_error("incomplete IR dispatch");
    const Dates finish=clock.finish();
    const stx_priroda::Pressure peak=ledger_.peak();
    const stx_priroda::Budget budget=stx_priroda::budget(target);
    const bool pressure=peak.integer>budget.integer_values || peak.vector>budget.vector_values;
    totals.constrained+=static_cast<Cost>(pressure);
    totals.fast+=finish.minimum;
    totals.padded+=finish.padded;
    return Exposure{finish.minimum,finish.padded,static_cast<Index>(pressure),high};
}

void Windows::commit(const std::span<Op> block,Instruction& end,Metrics& totals) {
    sorted_.clear();
    Index calls=0U;
    Index moved=0U;
    for (const Index index : order_) {
        const Group& group=jobs_[index];
        for (Index p=group.first;p<group.last;++p) {
            const Op& op=block[p];
            if (p!=sorted_.size()) {
                ++moved;
                totals.moved_calls+=static_cast<Cost>(op.kind==Kind::call);
            }
            totals.across_calls+=static_cast<Cost>(calls!=group.calls);
            calls+=static_cast<Index>(op.kind==Kind::call);
            sorted_.push_back(op);
        }
    }
    if (!moved) return;
    ++totals.changed;
    totals.displaced+=moved;
    Instruction* next=&end;
    for (std::size_t j=sorted_.size();j!=0U;--j) {
        Instruction& op=*sorted_[j-1U].instruction;
        if (op.getNextNode()!=next) op.moveBefore((*next).getIterator());
        next=&op;
    }
    std::copy(sorted_.begin(),sorted_.end(),block.begin());
}

Exposure Windows::run(const std::span<Op> block,const Phase phase,Metrics& totals) {
    Exposure result{};
    Index left=0U;
    for (Index i=0;i<block.size();++i) {
        const Kind kind=block[i].kind;
        if (kind!=Kind::fixed && !(phase==Phase::stalls && kind==Kind::call)) continue;
        const Index length=i-left;
        const std::span<Op> window=block.subspan(left,length);
        left=i+1U;
        if (!length) continue;
        Cost operands=0U;
        bool call=false;
        for (const Op& op : window) {
            operands+=(*op.instruction).getNumOperands();
            call|=op.kind==Kind::call;
        }
        if (phase==Phase::anchors && !call) continue;
        if (length==1U) {
            result.fast+=window.front().service.minimum;
            result.padded+=window.front().service.minimum+window.front().service.padding;
            continue;
        }
        if (length>stx_priroda::maximum_sites || operands+length>stx_priroda::maximum_operands ||
            operands+2U*length>edge_limit) {
            ++totals.capped;
            continue;
        }
        partition(window,phase);
        index(window,static_cast<Index>(operands),phase);
        ++totals.regions;
        totals.sites+=length;
        totals.groups+=jobs_.size();
        const Exposure here=schedule(totals);
        result.fast+=here.fast;
        result.padded+=here.padded;
        result.pressure=std::max(result.pressure,here.pressure);
        result.downstream=std::max(result.downstream,here.downstream);
        commit(window,*block[i].instruction,totals);
    }
    return result;
}
} // namespace stx_boot
