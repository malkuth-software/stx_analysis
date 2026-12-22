// LLVM owns the IR until the module has been written. No pointer to it is
// retained in the output. Site and block indices restart in each function.
#include <llvm/ADT/StringExtras.h>
#include <llvm/Analysis/ValueTracking.h>
#include <llvm/Bitcode/BitcodeWriter.h>
#include <llvm/IR/DebugInfoMetadata.h>
#include <llvm/IR/IRBuilder.h>
#include <llvm/IR/Instructions.h>
#include <llvm/IR/IntrinsicInst.h>
#include <llvm/Config/llvm-config.h>
#include <llvm/IR/Module.h>
#include <llvm/IR/ModuleSlotTracker.h>
#include <llvm/IR/Verifier.h>
#include <llvm/IRReader/IRReader.h>
#include <llvm/Support/FileSystem.h>
#include <llvm/Support/JSON.h>
#include <llvm/Support/SourceMgr.h>
#include <llvm/Support/raw_ostream.h>

#include <cstdint>
#include <exception>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace {
using namespace llvm;
using json::Array;
using json::Object;

using IDs = std::unordered_map<const llvm::Value*, unsigned>;
using BlockIDs = std::unordered_map<const BasicBlock*, unsigned>;
constexpr unsigned max_sites = 500000;
constexpr unsigned max_inputs = 4000000;

struct Sites {
    IDs definitions{};
    BlockIDs blocks{};
    std::vector<Instruction*> order{};
};

void number(Function& function, Sites& sites) {
    if (function.size() > max_sites || function.arg_size() > max_sites) {
        throw std::length_error("IR function is too large");
    }
    unsigned inputs = 0;
    unsigned block_id = 0;
    for (BasicBlock& block : function) {
        sites.blocks.emplace(&block, block_id);
        ++block_id;
        for (Instruction& inst : block) {
            if (sites.order.size() >= max_sites || inst.getNumOperands() > max_inputs - inputs) {
                throw std::length_error("IR function exceeds the site or operand limit");
            }
            inputs += inst.getNumOperands();
            const unsigned id = static_cast<unsigned>(sites.order.size());
            sites.definitions.emplace(&inst, id);
            sites.order.push_back(&inst);
        }
    }
}

struct Access {
    llvm::Value* address{};
    unsigned width{};
    bool ordered{};
};

[[nodiscard]] Access memory(Instruction& inst, const DataLayout& layout) {
    Access info{};
    Type* type = nullptr;
    if (LoadInst* load = dyn_cast<LoadInst>(&inst)) {
        info.address = (*load).getPointerOperand();
        info.ordered = !(*load).isSimple();
        type = inst.getType();
    } else if (StoreInst* store = dyn_cast<StoreInst>(&inst)) {
        info.address = (*store).getPointerOperand();
        info.ordered = !(*store).isSimple();
        type = (*(*store).getValueOperand()).getType();
    }
    if (type != nullptr) {
        const TypeSize size = layout.getTypeStoreSize(type);
        if (size.isScalable() || size.getFixedValue() > 4096 || layout.getPointerSizeInBits(0) > 64 ||
            layout.isNonIntegralPointerType((*info.address).getType()) ||
            (*(*info.address).getType()).getPointerAddressSpace() != 0) {
            info.ordered = true;
        } else {
            info.width = static_cast<unsigned>(size.getFixedValue());
        }
    }
    return info;
}

[[nodiscard]] std::string origin(const llvm::Value& input, const IDs& ids) {
    const llvm::Value* base = getUnderlyingObject(&input);
    std::string name = "unknown";
    if (const Argument* arg = dyn_cast<Argument>(base)) {
        name = "argument." + llvm::utostr((*arg).getArgNo());
    } else if (isa<GlobalValue>(base)) {
        name = "global." + (*base).getName().str();
    } else if (ids.contains(base)) {
        name = "site." + llvm::utostr(ids.at(base));
    }
    return name;
}

[[nodiscard]] std::string cost_class(const Instruction& inst, const Access& access) {
    if (access.ordered) return "barrier";
    if (isa<LoadInst>(inst)) return "load";
    if (isa<StoreInst>(inst)) return "store";
    if (isa<PHINode>(inst)) return "phi";
#if LLVM_VERSION_MAJOR >= 23
    if (isa<CondBrInst>(inst)) return "predicate";
    if (isa<UncondBrInst>(inst)) return "jump";
#else
    if (const BranchInst* branch = dyn_cast<BranchInst>(&inst)) {
        if ((*branch).isConditional()) return "predicate";
        return "jump";
    }
#endif
    if (isa<AssumeInst>(inst)) return "assume";
    if (isa<SwitchInst>(inst)) return "predicate";
    if (isa<SelectInst>(inst)) return "select";
    if (inst.mayReadOrWriteMemory() || inst.mayHaveSideEffects() || isa<CallBase>(inst)) return "barrier";
    switch (inst.getOpcode()) {
    case Instruction::Mul:
    case Instruction::FMul:
        return "multiply";
    case Instruction::SDiv:
    case Instruction::UDiv:
    case Instruction::FDiv:
    case Instruction::SRem:
    case Instruction::URem:
    case Instruction::FRem:
        return "divide";
    case Instruction::GetElementPtr:
        return "address";
    default:
        return "transform";
    }
}

[[nodiscard]] Object bank(Type& type, const DataLayout& layout) {
    if (!type.isSized()) return Object{{"bank", "unknown"}, {"bits", 0}};
    const TypeSize width = layout.getTypeSizeInBits(&type);
    if (width.isScalable()) return Object{{"bank", "unknown"}, {"bits", 0}};
    const std::uint64_t bits = width.getFixedValue();
    if (type.isIntegerTy() || type.isPointerTy()) return Object{{"bank", "integer"}, {"bits", bits}};
    if (type.isFloatingPointTy() || type.isVectorTy()) return Object{{"bank", "vector"}, {"bits", bits}};
    return Object{{"bank", "aggregate"}, {"bits", bits}};
}

void describe(Instruction& inst, const Sites& sites, const DataLayout& layout, Array& rows) {
    const Access access = memory(inst, layout);
    const std::string kind = cost_class(inst, access);
    Array uses{};
    Array inputs{};
    Array incoming{};
    Array exits{};
    if (PHINode* phi = dyn_cast<PHINode>(&inst)) {
        for (unsigned i = 0; i < (*phi).getNumIncomingValues(); ++i) {
            const llvm::Value* input = (*phi).getIncomingValue(i);
            const BasicBlock* from = (*phi).getIncomingBlock(i);
            int key = -1;
            if (sites.definitions.contains(input)) {
                key = static_cast<int>(sites.definitions.at(input));
            } else if (const Argument* arg = dyn_cast<Argument>(input)) {
                key = -2 - static_cast<int>((*arg).getArgNo());
            }
            incoming.push_back(Array{sites.blocks.at(from), key});
        }
    } else {
        for (const Use& operand : inst.operands()) {
            const llvm::Value* input = operand.get();
            if (sites.definitions.contains(input)) uses.push_back(sites.definitions.at(input));
            if (const Argument* arg = dyn_cast<Argument>(input)) inputs.push_back((*arg).getArgNo());
        }
    }
    if (inst.isTerminator()) {
        for (unsigned i = 0; i < inst.getNumSuccessors(); ++i) {
            exits.push_back(sites.blocks.at(inst.getSuccessor(i)));
        }
    }
    std::string file{};
    unsigned line = 0;
    unsigned column = 0;
    const DebugLoc loc = inst.getDebugLoc();
    if (loc) {
        const DILocation& location = *loc.get();
        file = location.getFilename().str();
        line = loc.getLine();
        column = loc.getCol();
    }
    Object row{{"op", inst.getOpcodeName()}, {"kind", kind}, {"block", sites.blocks.at(inst.getParent())},
               {"uses", std::move(uses)}, {"line", line}, {"column", column}};
    if (!file.empty()) row["file"] = std::move(file);
    if (!inputs.empty()) row["arguments"] = std::move(inputs);
    if (!(*inst.getType()).isVoidTy()) row["result"] = bank(*inst.getType(),layout);
    if (loc) {
        const DILocation* outer = (*loc.get()).getInlinedAt();
        if (outer != nullptr) {
            row["inlined_at"] = Object{{"file", (*outer).getFilename().str()},
                                       {"line", (*outer).getLine()}, {"column", (*outer).getColumn()}};
        }
    }
    if (!incoming.empty()) row["incoming"] = std::move(incoming);
    if (!exits.empty()) row["exits"] = std::move(exits);
    if (access.address != nullptr) {
        row["object"] = origin(*access.address, sites.definitions);
        row["bytes"] = access.width;
        if (sites.definitions.contains(access.address)) {
            row["address_source"] = sites.definitions.at(access.address);
        }
    }
    if (const CallBase* call = dyn_cast<CallBase>(&inst)) {
        const Function* target = (*call).getCalledFunction();
        if (target != nullptr) row["callee"] = (*target).getName().str();
        if (target != nullptr && !(*target).isIntrinsic()) {
            Array roots{};
            // Summarize only the first 16 argument positions. Do not mistake
            // the caller's return slot for the inspected receiver.
            const unsigned count = static_cast<unsigned>((*call).arg_size());
            row["indirect_result"] = (*call).hasStructRetAttr();
            for (unsigned i = 0; i < count && i < 16U; ++i) {
                const llvm::Value& argument = *(*call).getArgOperand(i);
                if (!(*argument.getType()).isPointerTy() || (*call).paramHasAttr(i, Attribute::StructRet)) {
                    continue;
                }
                roots.push_back(Array{i, origin(argument, sites.definitions)});
            }
            row["pointer_inputs"] = std::move(roots);
        }
    }
    rows.push_back(std::move(row));
}

// The diagnostic build records one invocation of a selected, single-threaded
// leaf. These hooks run only in the trace binary, never in timed binaries.
void instrument(Module& module, Function& function, const Sites& sites) {
    if (!function.use_empty() || function.hasFnAttribute(Attribute::Naked)) {
        throw std::invalid_argument("trace requires a separately compiled ordinary function");
    }
    for (Instruction* node : sites.order) {
        const Instruction& inst = *node;
        if (isa<AssumeInst>(inst)) continue;
        if (isa<CallBase, IndirectBrInst, UnreachableInst, ResumeInst>(inst) || inst.isEHPad()) {
            throw std::invalid_argument("trace requires a returning leaf without calls or EH");
        }
    }
    LLVMContext& context = module.getContext();
    Type* empty = Type::getVoidTy(context);
    IntegerType* word = Type::getInt64Ty(context);
    IntegerType* number_type = Type::getInt32Ty(context);
    FunctionType* signature = FunctionType::get(empty, {number_type, number_type, word}, false);
    if (module.getNamedValue("stx_record") != nullptr) throw std::invalid_argument("reserved symbol stx_record");
    const FunctionCallee hook = module.getOrInsertFunction("stx_record", signature);
    for (Argument& argument : function.args()) {
        if ((*argument.getType()).isPointerTy()) {
            argument.removeAttr(Attribute::Captures);
        }
    }
    function.setMemoryEffects(MemoryEffects::unknown());
    function.removeFnAttr(Attribute::NoSync);
    function.removeFnAttr(Attribute::NoFree);
    function.removeFnAttr(Attribute::Speculatable);
    function.removeFnAttr(Attribute::WillReturn);
    for (BasicBlock& block : function) {
        const unsigned index = sites.blocks.at(&block);
        IRBuilder<> builder(context);
        builder.SetInsertPoint(&block, block.getFirstInsertionPt());
        const unsigned tag = index == 0 ? 0U : 1U;
        builder.CreateCall(hook, {builder.getInt32(tag), builder.getInt32(index), builder.getInt64(0)});
    }
    for (Instruction* node : sites.order) {
        Instruction& inst = *node;
        const Access access = memory(inst, module.getDataLayout());
        if (access.address == nullptr || access.ordered) continue;
        IRBuilder<> builder(&inst);
        llvm::Value* address = builder.CreatePtrToInt(access.address, word);
        const unsigned index = sites.definitions.at(node);
        builder.CreateCall(hook, {builder.getInt32(2), builder.getInt32(index), address});
    }
}

// Only the selected graph receives instruction text. Ordinary scans
// stay compact and need no assembly numbering or symbol formatting.
void graph_details(Module& module,Function& function,const Sites& sites,Array& rows) {
    ModuleSlotTracker names(&module,false);
    names.incorporateFunction(function);
    std::string line{};
    std::size_t bytes{};
    for (unsigned i=0;i<sites.order.size();++i) {
        const Instruction& inst=*sites.order[i];
        line.clear();
        raw_string_ostream output(line);
        inst.print(output,names,true);
        const StringRef text=StringRef(line).trim();
        if (text.size()>65536U || text.size()>(8U<<20U)-bytes)
            throw std::length_error("graph instruction text limit");
        bytes+=text.size();
        Object& node=*rows[i].getAsObject();
        node["ir"]=text.str();
        if (const SwitchInst* branch=dyn_cast<SwitchInst>(&inst)) {
            Array cases{};
            cases.push_back("default");
            for (const SwitchInst::ConstCaseHandle& option : (*branch).cases()) {
                std::string label{};
                raw_string_ostream stream(label);
                (*option.getCaseValue()).printAsOperand(stream,false);
                cases.push_back(label);
            }
            node["choices"]=std::move(cases);
        }
    }
}

int extract(const int argc, char** argv) {
    if (argc != 2 && argc != 4) {
        errs() << "usage: stx-extract input.ll|bc [exact_function_name traced.bc | --inspect exact_function_name]\n";
        return 2;
    }
    std::uint64_t input_size = 0;
    const std::error_code stat_error = sys::fs::file_size(argv[1], input_size);
    if (stat_error || input_size == 0 || input_size > (512ULL << 20U)) {
        errs() << "expected a non-empty IR file up to 512 MiB\n";
        return 2;
    }
    LLVMContext context{};
    SMDiagnostic why{};
    std::unique_ptr<Module> module = parseIRFile(argv[1], why, context);
    if (!module) {
        why.print(argv[0], errs());
        return 2;
    }
    if (verifyModule(*module, &errs())) return 2;
    const bool inspect=argc==4 && std::string_view(argv[2])=="--inspect";
    const bool trace=argc==4 && !inspect;
    bool found = false;
    for (Function& function : *module) {
        if (function.isDeclaration()) continue;
        if (argc == 4 && function.getName() != argv[inspect ? 3 : 2]) continue;
        if (inspect && function.size()>2048U) throw std::length_error("graph block limit");
        Sites sites{};
        number(function, sites);
        if (inspect && sites.order.size()>65536U) throw std::length_error("graph instruction limit");
        Array rows{};
        rows.reserve(sites.order.size());
        for (Instruction* node : sites.order) describe(*node, sites, (*module).getDataLayout(), rows);
        if (inspect) graph_details(*module,function,sites,rows);
        Object record{{"format", 1}, {"function", function.getName().str()}, {"sites", std::move(rows)}};
        Array arguments{};
        for (const Argument& arg : function.args()) {
            arguments.push_back(bank(*arg.getType(), (*module).getDataLayout()));
        }
        record["arguments"] = std::move(arguments);
        if (trace) instrument(*module, function, sites);
        outs() << json::Value(std::move(record)) << '\n';
        found = true;
    }
    if (inspect && !found) throw std::invalid_argument("function missing");
    if (trace) {
        if (!found || verifyModule(*module, &errs())) {
            errs() << "function missing or instrumented module invalid\n";
            return 2;
        }
        std::error_code error{};
        raw_fd_ostream output(argv[3], error, sys::fs::CD_CreateNew);
        if (error) {
            errs() << error.message() << '\n';
            return 2;
        }
        WriteBitcodeToFile(*module, output);
        output.close();
        if (output.has_error()) {
            errs() << output.error().message() << "\n";
            output.clear_error();
            return 2;
        }
    }
    outs().flush();
    const bool failed = outs().has_error();
    return failed ? 2 : 0;
}
}

int main(const int argc, char** argv) {
    try {
        const int status = extract(argc, argv);
        return status;
    } catch (const std::exception& failure) {
        llvm::errs() << failure.what() << '\n';
        return 2;
    }
}
