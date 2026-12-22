// Lower LLVM SSA identities to the independent stx.flow.1 boundary.
// All storage belongs to this compilation unit. Module objects outlive
// the lookup tables. Unknown dynamic paths remain separate observations.
#include <llvm/Config/llvm-config.h>
#include <llvm/IR/Function.h>
#include <llvm/IR/DebugInfoMetadata.h>
#include <llvm/IR/Instructions.h>
#include <llvm/IR/IntrinsicInst.h>
#include <llvm/IR/Module.h>
#include <llvm/IR/Verifier.h>
#include <llvm/IRReader/IRReader.h>
#include <llvm/Support/FileSystem.h>
#include <llvm/Support/JSON.h>
#include <llvm/Support/SourceMgr.h>
#include <llvm/Support/raw_ostream.h>

#include <algorithm>
#include <charconv>
#include <cstdint>
#include <exception>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace {
using namespace llvm;
using Id=std::uint32_t;
constexpr Id unknown=std::numeric_limits<Id>::max();
constexpr Id sites_limit=4000000U;
constexpr Id function_limit=262144U;
constexpr Id operands_limit=16000000U;

// This is a private path supplied by the analyst, never an inferred
// frequency or a choice of the most convenient arm of a branch.
struct Path {
    std::vector<const BasicBlock*> blocks{};
    std::vector<Id> numbers{};
    Id sites{};
};

struct Entry {
    const Function* target{};
    Id outstanding{};
    Id emitted{unknown};
    std::vector<Id> parents{};
    bool closed{};
    bool independent{};
    std::unique_ptr<Path> path{};
};

struct Namespace {
    std::unordered_map<const Function*,Id> identity{};
    std::vector<Entry> definitions{};
    std::vector<Id> order{};
    Id output{};
};

struct Code {
    const char* name{};
    unsigned duration{};
};

[[nodiscard]] char category(Type& type,const DataLayout& layout) {
    if (type.isVoidTy()) return '-';
    if (!type.isSized()) return 'u';
    const TypeSize width=layout.getTypeSizeInBits(&type);
    if (width.isScalable()) return 'u';
    const std::uint64_t bits=width.getFixedValue();
    if (bits<=64U && (type.isIntegerTy() || type.isPointerTy())) return 'i';
    if (bits<=128U && (type.isVectorTy() || type.isFloatingPointTy())) return 'v';
    return 'u';
}

[[nodiscard]] bool single(const Function& function) {
    const bool result=!function.empty() && &function.front()==&function.back() && !function.isVarArg() &&
                      isa<ReturnInst>(function.front().getTerminator());
    return result;
}

[[nodiscard]] bool can_float(const Function& function) {
    if (!single(function) || !function.doesNotThrow() || !function.doesNotAccessMemory() ||
        !function.hasFnAttribute(Attribute::WillReturn) || function.isConvergent()) return false;
    for (const Instruction& inst : function.front()) {
        if (isa<CallBase,AllocaInst>(inst) || inst.mayHaveSideEffects() || inst.mayReadOrWriteMemory()) return false;
    }
    return true;
}

[[nodiscard]] Id callee(const Namespace& module, const CallBase& call) {
    const Function* target=call.getCalledFunction();
    if (target==nullptr || call.hasOperandBundles() || !isa<CallInst>(call) ||
        (*target).isIntrinsic() || (*target).getFunctionType()!=call.getFunctionType() ||
        (*target).getCallingConv()!=call.getCallingConv() || !(*target).hasExactDefinition()) return unknown;
    const std::unordered_map<const Function*,Id>::const_iterator found=module.identity.find(target);
    if (found==module.identity.end()) return unknown;
    if (!module.definitions[(*found).second].closed) return unknown;
    return (*found).second;
}

void select_path(const Module& input,Namespace& names,const StringRef symbol,std::string_view route,
                 Id& sites,Id& operands) {
    const Function* fn=input.getFunction(symbol);
    if (fn==nullptr || (*fn).isDeclaration() || (*fn).isVarArg())
        throw std::invalid_argument("path requires a defined non-variadic function");
    Entry& entry=names.definitions.at(names.identity.at(fn));
    if (entry.path || route.empty() || route.back()==',') throw std::invalid_argument("duplicate or empty path");
    std::vector<const BasicBlock*> blocks{};
    blocks.reserve((*fn).size());
    for (const BasicBlock& block : *fn) blocks.push_back(&block);
    std::unique_ptr<Path> selected=std::make_unique<Path>();
    Path& path=*selected;
    const BasicBlock* previous=nullptr;
    while (!route.empty()) {
        const std::size_t cut=route.find(',');
        const std::string_view field=route.substr(0,cut);
        Id index{};
        const char* end=field.data()+field.size();
        const std::from_chars_result result=std::from_chars(field.data(),end,index);
        if (result.ec!=std::errc{} || result.ptr!=end || index>=blocks.size())
            throw std::invalid_argument("invalid path ordinal");
        route.remove_prefix(field.size()+static_cast<std::size_t>(cut!=std::string_view::npos));
        const BasicBlock& block=*blocks[index];
        if (previous==nullptr) {
            if (index!=0U) throw std::invalid_argument("path must start at entry");
        } else {
            const Instruction& branch=*(*previous).getTerminator();
#if LLVM_VERSION_MAJOR >= 23
            const bool valid=isa<UncondBrInst,CondBrInst,SwitchInst>(branch);
#else
            const bool valid=isa<BranchInst,SwitchInst>(branch);
#endif
            if (!valid)
                throw std::invalid_argument("unsupported path terminator");
            bool connected=false;
            for (unsigned k=0;k<branch.getNumSuccessors();++k) {
                if (branch.getSuccessor(k)==&block) {
                    connected=true;
                    break;
                }
            }
            if (!connected) throw std::invalid_argument("path skips a successor");
        }
        if (block.size()>sites_limit-sites) throw std::length_error("expanded path site limit");
        sites+=static_cast<Id>(block.size());
        path.sites+=static_cast<Id>(block.size());
        for (const Instruction& inst : block) {
            if (inst.getNumOperands()>operands_limit-operands) throw std::length_error("expanded path operand limit");
            operands+=inst.getNumOperands();
        }
        path.blocks.push_back(&block);
        path.numbers.push_back(index);
        previous=&block;
    }
    if (previous==nullptr || !isa<ReturnInst>((*previous).getTerminator()))
        throw std::invalid_argument("path must end at a return");
    entry.closed=true;
    entry.independent=false;
    entry.path=std::move(selected);
}

void dependencies(Namespace& names,const Id parent,const BasicBlock& block) {
    for (const Instruction& inst : block) {
        if (const CallBase* call=dyn_cast<CallBase>(&inst)) {
            const Id id=callee(names,*call);
            if (id!=unknown) {
                names.definitions[id].parents.push_back(parent);
                ++names.definitions[parent].outstanding;
            }
        }
    }
}

void number(const Module& input,Namespace& names,const int argc,char** argv,const int start) {
    Id count=0;
    Id sites=0;
    Id operands=0;
    for (const Function& function : input) {
        if (function.isDeclaration()) continue;
        const Id id=static_cast<Id>(names.definitions.size());
        if (function.size()>function_limit-count || function.arg_size()>65535U)
            throw std::length_error("module body limit");
        count+=static_cast<Id>(function.size());
        names.identity.emplace(&function,id);
        Entry entry{};
        entry.target=&function;
        entry.closed=single(function);
        entry.independent=can_float(function);
        for (const BasicBlock& block : function) {
            if (block.size()>sites_limit-sites) throw std::length_error("module site limit");
            sites+=static_cast<Id>(block.size());
            for (const Instruction& inst : block) {
                if (inst.getNumOperands()>operands_limit-operands) throw std::length_error("module operand limit");
                operands+=inst.getNumOperands();
            }
        }
        names.definitions.push_back(std::move(entry));
    }
    for (int i=start;i<argc;i+=3) {
        if (argc-i<3 || std::string_view(argv[i])!="--path")
            throw std::invalid_argument("expected --path SYMBOL BLOCKS");
        select_path(input,names,argv[i+1],argv[i+2],sites,operands);
    }
    // Bottom-up naming permits a single pass in the consumer. Never expand
    // recursive edges or assert a particular successor for a branch.
    for (Id i=0;i<names.definitions.size();++i) {
        Entry& entry=names.definitions[i];
        if (entry.path) {
            for (const BasicBlock* block : (*entry.path).blocks) dependencies(names,i,*block);
        } else {
            for (const BasicBlock& block : *entry.target) dependencies(names,i,block);
        }
        if (entry.outstanding==0U) names.order.push_back(i);
    }
    for (std::size_t cursor=0;cursor<names.order.size();++cursor) {
        const Id item=names.order[cursor];
        for (const Id parent : names.definitions[item].parents) {
            Entry& waiting=names.definitions[parent];
            --waiting.outstanding;
            if (waiting.outstanding==0U) names.order.push_back(parent);
        }
    }
    for (Id i=0;i<names.definitions.size();++i) {
        if (names.definitions[i].outstanding!=0U) names.order.push_back(i);
    }
}

[[nodiscard]] Code service(const Instruction& inst) {
    if (const LoadInst* load=dyn_cast<LoadInst>(&inst)) {
        if ((*load).isSimple()) return Code{"load",8U};
        return Code{"opaque",1U};
    }
    if (const StoreInst* store=dyn_cast<StoreInst>(&inst)) {
        if ((*store).isSimple()) return Code{"store",2U};
        return Code{"opaque",1U};
    }
    if (isa<PHINode,AssumeInst>(inst)) return Code{"marker",0U};
    if (isa<CallBase>(inst)) {
        if (const IntrinsicInst* builtin=dyn_cast<IntrinsicInst>(&inst)) {
            if (!(*builtin).mayReadOrWriteMemory() && !(*builtin).mayHaveSideEffects()) return Code{"compute",1U};
        }
        if (const CallInst* call=dyn_cast<CallInst>(&inst)) {
            const Function* target=(*call).getCalledFunction();
            if (target!=nullptr && !(*target).isIntrinsic() && !(*call).isConvergent() &&
                !(*call).cannotDuplicate() && !(*call).hasOperandBundles() && !(*call).isMustTailCall() &&
                (*call).doesNotThrow() && !(*call).canReturnTwice() && !(*call).doesNotReturn()) {
                return Code{"external",1U};
            }
        }
        return Code{"opaque",1U};
    }
    if (inst.isTerminator()) return Code{"branch",1U};
    if (inst.mayReadOrWriteMemory() || inst.mayHaveSideEffects()) return Code{"opaque",1U};
    switch (inst.getOpcode()) {
    case Instruction::Select: return Code{"select",1U};
    case Instruction::Mul:
    case Instruction::FMul: return Code{"mul",3U};
    case Instruction::UDiv:
    case Instruction::SDiv:
    case Instruction::FDiv:
    case Instruction::URem:
    case Instruction::SRem:
    case Instruction::FRem: return Code{"div",12U};
    default: return Code{"compute",1U};
    }
}

struct BlockInputs {
    std::unordered_map<const Value*,Id> ids{};
    std::string types{};
    std::vector<Id> crossing{};
};

void add_parameter(BlockInputs& inputs,const Value& value,const DataLayout& layout) {
    const Id id=static_cast<Id>(inputs.types.size());
    if (inputs.ids.emplace(&value,id).second) inputs.types.push_back(category(*value.getType(),layout));
}

void collect(const BasicBlock& block,const bool closed,const DataLayout& layout,BlockInputs& state) {
    state.ids.clear();
    state.types.clear();
    state.crossing.clear();
    if (closed) {
        for (const Argument& arg : (*block.getParent()).args()) add_parameter(state,arg,layout);
    }
    for (const Instruction& inst : block) {
        if (isa<PHINode>(inst)) continue;
        for (const Use& use : inst.operands()) {
            const Value& value=*use.get();
            if (!closed && isa<Argument>(value)) add_parameter(state,value,layout);
            if (const Instruction* prior=dyn_cast<Instruction>(&value)) {
                if ((*prior).getParent()!=&block) add_parameter(state,value,layout);
            }
        }
    }
    Id key=static_cast<Id>(state.types.size());
    for (const Instruction& inst : block) {
        state.ids.emplace(&inst,key);
        if (!closed) {
            for (const User* user : inst.users()) {
                const Instruction* other=dyn_cast<Instruction>(user);
                if (other==nullptr || (*other).getParent()!=&block || isa<PHINode>(*other)) {
                    state.crossing.push_back(key);
                    break;
                }
            }
        }
        ++key;
    }
}

void operand(raw_ostream& out,const Value& item,const BlockInputs& state) {
    if (isa<Argument,Instruction>(item)) out << ' ' << state.ids.at(&item);
    else out << " _";
}

void map_event(json::Array& links,const Instruction& inst,const Id site) {
    const DebugLoc location=inst.getDebugLoc();
    json::Array point{site,inst.getOpcodeName(),location ? location.getLine() : 0U,
                      location ? location.getCol() : 0U};
    if (const CallBase* call=dyn_cast<CallBase>(&inst)) {
        if (const Function* callee_name=(*call).getCalledFunction())
            point.push_back((*callee_name).getName().str());
    }
    if (location) {
        const StringRef name=(*location.get()).getFilename();
        const std::size_t slash=name.find_last_of("/\\");
        const StringRef leaf=slash==StringRef::npos ? name : name.substr(slash+1U);
        if (leaf.size()>4096U) throw std::length_error("source filename limit");
        if (point.size()==4U) point.push_back("");
        point.push_back(leaf.str());
    }
    links.push_back(std::move(point));
}

void emit_instruction(const Instruction& inst,const DataLayout& layout,const Namespace& names,
                      const BlockInputs& state,const char result) {
    raw_ostream& out=outs();
    const char bank=isa<ReturnInst>(inst) ? result : category(*inst.getType(),layout);
    const CallBase* call=dyn_cast<CallBase>(&inst);
    const Id parent=call==nullptr ? unknown : callee(names,*call);
    if (parent!=unknown && names.definitions[parent].emitted!=unknown) {
        const Entry& target=names.definitions[parent];
        const Code charge=service(inst);
        const bool candidate=std::string_view(charge.name)=="external";
        const char* type=candidate ? (target.independent ? "call " : "ordered ") : "fixed ";
        out << type << bank << " 1 @" << target.emitted;
        for (const Use& arg : (*call).args()) operand(out,*arg.get(),state);
    } else {
        const Code work=service(inst);
        out << work.name << ' ' << bank << ' ' << work.duration;
        if (!isa<PHINode>(inst)) {
            for (const Use& item : inst.operands()) {
                if (isa<Instruction,Argument>(*item.get())) operand(out,*item.get(),state);
            }
        }
    }
    out << '\n';
}

// An occurrence carries its own SSA results. In a loop the definitions
// entering a PHI all belong to the prior iteration, including mutual
// exchanges. Save the entire incoming group before assigning any new ID.
void emit_path(Namespace& names,const Id id,const DataLayout& layout,BlockInputs& state,const bool mapping) {
    Entry& entry=names.definitions[id];
    const Function& function=*entry.target;
    const Path& path=*entry.path;
    state.ids.clear();
    state.types.clear();
    state.crossing.clear();
    for (const Argument& arg : function.args()) add_parameter(state,arg,layout);
    const Id args=static_cast<Id>(state.types.size());
    const Id instance=names.output;
    ++names.output;
    const char result=category(*function.getReturnType(),layout);
    const std::uint64_t scoped=(std::uint64_t{1}<<63U) + instance + 1U;
    raw_ostream& out=outs();
    out << "body f" << id << ".path " << scoped << " ordered " << result << ' ';
    if (state.types.empty()) out << '-';
    else out << state.types;
    out << '\n';
    Id site=0;
    std::vector<Id> incoming{};
    const BasicBlock* previous=nullptr;
    json::Array events{};
    json::Array offsets{};
    for (const BasicBlock* selected : path.blocks) {
        const BasicBlock& block=*selected;
        if (mapping) offsets.push_back(site);
        incoming.clear();
        for (const Instruction& inst : block) {
            const PHINode* phi=dyn_cast<PHINode>(&inst);
            if (phi==nullptr) break;
            if (previous==nullptr) throw std::invalid_argument("unknown entry PHI");
            const Value* value=(*phi).getIncomingValueForBlock(previous);
            const Id source=isa<Instruction,Argument>(*value) ? state.ids.at(value) : unknown;
            incoming.push_back(source);
        }
        Id index=0;
        for (const Instruction& inst : block) {
            if (mapping) map_event(events,inst,site);
            if (index<incoming.size()) {
                const char bank=category(*inst.getType(),layout);
                out << "marker " << bank << " 0 ";
                if (incoming[index]==unknown) out << '_';
                else out << incoming[index];
                out << '\n';
                ++index;
            } else {
                emit_instruction(inst,layout,names,state,result);
            }
            state.ids.insert_or_assign(&inst,args+site);
            ++site;
        }
        previous=selected;
    }
    out << "end";
    if (result!='-') out << ' ' << args+site-1U;
    out << '\n';
    if (mapping) {
        json::Array route{};
        for (const Id ordinal : path.numbers) route.push_back(ordinal);
        json::Object row{{"id",instance},{"function",function.getName().str()},{"block",0},
                         {"closed",true},{"sites",path.sites},{"live_out",0}};
        row["events"]=std::move(events);
        row["path"]=std::move(route);
        row["offsets"]=std::move(offsets);
        errs() << json::Value(std::move(row)) << '\n';
    }
    entry.emitted=instance;
}

void emit(const Module& module,Namespace& names,const Id id,BlockInputs& state,const bool mapping) {
    Entry& entry=names.definitions[id];
    const Function& function=*entry.target;
    const DataLayout& layout=module.getDataLayout();
    if (entry.path) {
        emit_path(names,id,layout,state,mapping);
        return;
    }
    Id b=0;
    for (const BasicBlock& block : function) {
        collect(block,entry.closed,layout,state);
        raw_ostream& out=outs();
        const char result=entry.closed ? category(*function.getReturnType(),layout) : '-';
        const Id instance=names.output;
        ++names.output;
        const std::uint64_t scoped=(std::uint64_t{1}<<63U) + instance + 1U;
        out << "body f" << id << ".b" << b << " " << scoped;
        out << (entry.independent ? " independent " : " ordered ") << result << ' ';
        if (state.types.empty()) out << '-';
        else out << state.types;
        out << '\n';
        if (mapping) {
            json::Array links{};
            Id site=0;
            for (const Instruction& inst : block) {
                map_event(links,inst,site);
                ++site;
            }
            json::Object row{{"id",instance},{"function",function.getName().str()},{"block",b},
                             {"closed",entry.closed},{"sites",static_cast<std::uint64_t>(block.size())},
                             {"live_out",static_cast<std::uint64_t>(state.crossing.size())}};
            row["events"]=std::move(links);
            std::string text{};
            raw_string_ostream stream(text);
            stream << json::Value(std::move(row)) << '\n';
            errs() << text;
        }
        for (const Instruction& inst : block) {
            emit_instruction(inst,layout,names,state,result);
        }
        if (!state.crossing.empty()) {
            out << "marker - 0";
            for (const Id live : state.crossing) out << ' ' << live;
            out << '\n';
        }
        out << "end";
        if (result!='-') out << ' ' << state.ids.at(block.getTerminator());
        out << '\n';
        if (entry.closed) entry.emitted=instance;
        ++b;
    }
}

[[nodiscard]] Id find_body(const Module& module,const Namespace& names,const StringRef name) {
    const Function* fn=module.getFunction(name);
    if (!fn || (*fn).isDeclaration()) throw std::invalid_argument("no such function definition");
    const Id id=names.identity.at(fn);
    return id;
}

// Emit a bounded set of independent scenarios for the graph viewer.
// Reuse any closed helpers. A self-edge stays unbound on every route,
// so a subsequent scenario cannot inherit the previous observation.
void routes(const Module& module,Namespace& names,BlockInputs& state,const int argc,char** argv) {
    const Id viewer=find_body(module,names,argv[3]);
    const Id parent=std::string_view(argv[4])=="-" ? unknown : find_body(module,names,argv[4]);
    if (parent==viewer || (parent!=unknown && !names.definitions[parent].closed))
        throw std::invalid_argument("choose a distinct straight-line parent");
    std::vector<unsigned char> used(names.definitions.size(),0U);
    std::vector<Id> needed{viewer};
    used[viewer]=1U;
    if (parent!=unknown) {
        used[parent]=1U;
        needed.push_back(parent);
    }
    for (std::size_t i=0;i<needed.size();++i) {
        const Entry& entry=names.definitions[needed[i]];
        for (const BasicBlock& block : *entry.target) {
            for (const Instruction& inst : block) {
                const CallBase* call=dyn_cast<CallBase>(&inst);
                if (!call) continue;
                const Id child=callee(names,*call);
                if (child==unknown || used[child]) continue;
                used[child]=1U;
                needed.push_back(child);
            }
        }
    }
    Id sites=0;
    Id operands=0;
    for (const Id id : names.order) {
        if (!used[id] || id==viewer || id==parent) continue;
        const Function& fn=*names.definitions[id].target;
        sites+=static_cast<Id>(fn.front().size());
        for (const Instruction& inst : fn.front()) operands+=inst.getNumOperands();
        emit(module,names,id,state,true);
    }
    Entry& target=names.definitions[viewer];
    for (int i=5;i<argc;++i) {
        target.path.reset();
        target.emitted=unknown;
        if (parent!=unknown) names.definitions[parent].emitted=unknown;
        select_path(module,names,argv[3],argv[i],sites,operands);
        if (names.output>function_limit-2U) throw std::length_error("too many graph bodies");
        emit(module,names,viewer,state,true);
        if (parent!=unknown) {
            const Function& caller=*names.definitions[parent].target;
            const BasicBlock& block=caller.front();
            if (block.size()>sites_limit-sites) throw std::length_error("graph parent site limit");
            sites+=static_cast<Id>(block.size());
            for (const Instruction& inst : block) {
                if (inst.getNumOperands()>operands_limit-operands)
                    throw std::length_error("graph parent operand limit");
                operands+=inst.getNumOperands();
            }
            emit(module,names,parent,state,true);
        }
    }
}

int run(const int argc,char** argv) {
    if (argc<2) return 2;
    const bool mapping=argc>2 && std::string_view(argv[2])=="--map";
    const bool grouped=argc>2 && std::string_view(argv[2])=="--routes";
    const int start=mapping ? 3 : 2;
    if (grouped ? (argc<6 || argc>261) : (argc-start)%3!=0) return 2;
    std::uint64_t size=0;
    const std::error_code failure=sys::fs::file_size(argv[1],size);
    if (failure || size==0U || size>(512ULL<<20U)) throw std::length_error("invalid LLVM file size");
    LLVMContext context{};
    SMDiagnostic error{};
    std::unique_ptr<Module> module=parseIRFile(argv[1],error,context);
    if (!module) {
        error.print("stx-flow",errs());
        return 1;
    }
    if (verifyModule(*module,&errs())) return 1;
    Namespace names{};
    number(*module,names,argc,argv,grouped ? argc : start);
    BlockInputs state{};
    outs() << "stx.flow.1\n";
    if (grouped) routes(*module,names,state,argc,argv);
    else {
        for (const Id id : names.order) emit(*module,names,id,state,mapping);
    }
    outs().flush();
    if (outs().has_error()) return 1;
    return 0;
}
}

int main(const int argc,char** argv) {
    try {
        const int status=run(argc,argv);
        if (status==2) llvm::errs() << "usage: stx-flow module.bc [--map] [--path SYMBOL BLOCKS]...\n"
                                       "or stx-flow module.bc --routes SYMBOL PARENT|- BLOCKS...\n";
        return status;
    } catch (const std::exception& error) {
        llvm::errs() << error.what() << '\n';
        return 1;
    }
}
