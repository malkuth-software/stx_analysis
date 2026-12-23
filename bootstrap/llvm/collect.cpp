// Read only the completed first round's native Mach-O objects. No source,
// execution profile or preferred order is stored in the feedback file.
#include "index.hpp"
#include <llvm/ADT/StringMap.h>
#include <llvm/BinaryFormat/MachO.h>
#include <llvm/Object/ObjectFile.h>
#include <llvm/Support/Error.h>
#include <algorithm>
#include <array>
#include <bit>
#include <cstdio>
#include <llvm/Support/raw_ostream.h>
#include <iostream>
#include <string>

namespace {
using namespace stx_boot;
using llvm::object::ObjectFile;
using llvm::object::SymbolRef;
using llvm::object::SectionRef;
using llvm::object::RelocationRef;
using llvm::StringRef;

struct Symbol {
    Unit owner{absent};
    bool weak{};
    bool duplicate{};
    bool ambiguous{};
};
struct Function {
    Cost offset{};
    Unit body{};
};
struct Request {
    Unit caller{};
    Index name{};
};
struct Totals {
    Cost bytes{};
    Cost reads{};
    Cost indirect{};
    Cost calls{};
    Cost external{};
    Cost ambiguous{};
    Cost cross{};
    Cost local{};
    Cost indexed{};
    Index files{};
};

template<typename T>
[[nodiscard]] T take(llvm::Expected<T> value) {
    if (!value) throw std::runtime_error(llvm::toString(value.takeError()));
    return std::move(*value);
}

[[nodiscard]] bool by_start(const Function& a,const Function& b) {
    if (a.offset!=b.offset) return a.offset<b.offset;
    return a.body.id<b.body.id;
}

[[nodiscard]] Unit source(const std::vector<Function>& sites,const Cost at) {
    const Function bound{at,Unit{absent}};
    const std::vector<Function>::const_iterator end=
        std::upper_bound(sites.begin(),sites.end(),bound,by_start);
    if (end==sites.begin()) return Unit{absent};
    return (*(end-1)).body;
}

class Census final {
public:
    void object(const std::string& filename) {
        if (totals_.files>=100000U) throw std::length_error("object limit");
        ++totals_.files;
        llvm::object::OwningBinary<ObjectFile> input=take(ObjectFile::createObjectFile(filename));
        const ObjectFile& binary=*input.getBinary();
        if (!binary.isMachO() || binary.getArch()!=llvm::Triple::aarch64 || !binary.isLittleEndian())
            throw std::invalid_argument("need native AArch64 Mach-O objects");
        for (const SectionRef& sec : binary.sections()) {
            if (!sec.isText() || !sec.getSize()) continue;
            text(binary,sec);
        }
    }

    void finish(const std::string& path) {
        for (const Request item : pending_) {
            const Symbol& target=bindings_[item.name];
            if (target.ambiguous || target.owner.id==absent) {
                weights_[item.caller.id].flags|=opaque;
                ++totals_.external;
                totals_.ambiguous+=static_cast<Cost>(target.ambiguous);
                continue;
            }
            if (target.duplicate) weights_[item.caller.id].flags|=multiple;
            connect(item.caller,target.owner);
            totals_.cross+=static_cast<Cost>(files_[item.caller.id]!=files_[target.owner.id]);
        }
        Network calls{};
        calls.build(static_cast<Index>(weights_.size()),links_);
        const Summary report=calls.propagate(weights_);
        save(path);
        std::cout<<"{\"objects\":"<<totals_.files<<",\"definitions\":"<<weights_.size()
            <<",\"exported_names\":"<<totals_.indexed<<",\"direct_sites\":"<<totals_.calls
            <<",\"internal_bound\":"<<totals_.local<<",\"bound_edges\":"<<links_.size()
            <<",\"cross_object\":"<<totals_.cross<<",\"unresolved_direct\":"<<totals_.external
            <<",\"ambiguous\":"<<totals_.ambiguous<<",\"indirect\":"<<totals_.indirect
            <<",\"text_bytes\":"<<totals_.bytes<<",\"loads_estimated\":"<<totals_.reads
            <<",\"sccs\":"<<report.components<<",\"cyclic_groups\":"<<report.cycles
            <<",\"cyclic_edges\":"<<report.internal_edges<<",\"dag_edges\":"<<report.resolved
            <<",\"saturated\":"<<report.saturated_nodes<<",\"depth\":"<<report.depth<<"}\n";
    }

private:
    std::vector<Weight> weights_{};
    std::vector<Index> files_{};
    std::vector<Link> links_{};
    std::vector<Request> pending_{};
    llvm::StringMap<Index> names_{};
    std::vector<Symbol> bindings_{};
    Totals totals_{};

    [[nodiscard]] Index intern(const StringRef name) {
        const Index id=static_cast<Index>(bindings_.size());
        if (id>=vertex_limit) throw std::length_error("global symbol limit");
        const std::pair<llvm::StringMap<Index>::iterator,bool> item=names_.try_emplace(name,id);
        if (item.second) bindings_.push_back(Symbol{});
        return (*item.first).getValue();
    }

    void define(const StringRef raw,const Unit site,const unsigned flags) {
        if (!(flags&SymbolRef::SF_Global)) return;
        const StringRef name=raw.drop_front();
        const Index id=intern(name);
        Symbol& target=bindings_[id];
        const bool weak=(flags&SymbolRef::SF_Weak)!=0U;
        if (target.owner.id==absent || (target.weak && !weak)) {
            target=Symbol{site,weak,false,false};
            return;
        }
        // Several link products may contain unrelated strong definitions
        // with the same spelling. Never bind an external caller to those.
        target.duplicate=true;
        if (!weak && !target.weak) target.ambiguous=true;
    }

    void connect(const Unit from,const Unit to) {
        if (links_.size()>=edge_limit) throw std::length_error("too many call edges");
        links_.push_back(Link{from,to});
    }

    void text(const ObjectFile& binary,const SectionRef& section) {
        const StringRef bytes=take(section.getContents());
        if (bytes.size()>max_index) throw std::length_error("section size");
        totals_.bytes+=bytes.size();
        std::vector<Function> bodies{};
        llvm::StringMap<Unit> local{};
        for (const SymbolRef& sym : binary.symbols()) {
            const StringRef name=take(sym.getName());
            if (name.size()<2U || !name.starts_with("_") || !section.containsSymbol(sym)) continue;
            const Cost at=take(sym.getAddress())-section.getAddress();
            if (at>=bytes.size() || at%4U) continue;
            if (weights_.size()>=vertex_limit) throw std::length_error("too many functions");
            const Unit body{static_cast<Index>(weights_.size())};
            weights_.push_back(Weight{});
            files_.push_back(totals_.files);
            bodies.push_back(Function{at,body});
            local.try_emplace(name,body);
            define(name,body,take(sym.getFlags()));
        }
        if (bodies.empty()) return;
        std::sort(bodies.begin(),bodies.end(),by_start);
        for (std::size_t i=0;i<bodies.size();++i) {
            const Cost end=i+1U<bodies.size()?bodies[i+1U].offset:bytes.size();
            const Cost start=bodies[i].offset;
            Weight& w=weights_[bodies[i].body.id];
            Cost loads=0U;
            Cost indirect=0U;
            // Fixed-width instruction classes give advisory transport
            // charges. Only relocations are used as inter-object links.
            for (Cost pos=start;pos+4U<=end;pos+=4U) {
                std::uint32_t bits=0U;
                std::memcpy(&bits,bytes.data()+pos,sizeof(bits));
                loads+=static_cast<Cost>((bits&0x0a400000U)==0x08400000U);
                indirect+=static_cast<Cost>((bits&0xfffffc1fU)==0xd63f0000U);
            }
            totals_.reads+=loads;
            totals_.indirect+=indirect;
            if (indirect || start==end) w.flags|=opaque;
            w.work=(end-start)/4U+3U*loads;
            w.chain=w.work;
        }
        for (const RelocationRef& reloc : section.relocations()) {
            if (reloc.getType()!=llvm::MachO::ARM64_RELOC_BRANCH26) continue;
            const Cost at=reloc.getOffset();
            if (at+4U>bytes.size()) throw std::runtime_error("invalid relocation");
            const Unit from=source(bodies,at);
            if (from.id==absent) continue;
            const llvm::object::symbol_iterator target=reloc.getSymbol();
            if (target==binary.symbol_end()) {
                weights_[from.id].flags|=opaque;
                continue;
            }
            const StringRef name=take((*target).getName());
            if (name.size()<2U || !name.starts_with("_")) continue;
            ++totals_.calls;
            const llvm::StringMap<Unit>::const_iterator found=local.find(name);
            if (found!=local.end()) {
                connect(from,(*found).getValue());
                ++totals_.local;
            } else {
                if (pending_.size()>=edge_limit) throw std::length_error("pending edges");
                const Index id=intern(name.drop_front());
                pending_.push_back(Request{from,id});
            }
        }
    }

    void save(const std::string& file) {
        const Cost capacity=std::bit_ceil(std::max<Cost>(2U,2U*names_.size()));
        const Cost base=sizeof(Header)+capacity*sizeof(Slot);
        if (base>max_index) throw std::length_error("table size");
        std::vector<Slot> slots(capacity);
        std::string text{};
        for (const llvm::StringMapEntry<Index>& entry : names_) {
            const Symbol& sym=bindings_[entry.getValue()];
            if (sym.owner.id==absent || sym.ambiguous) continue;
            const StringRef name=entry.getKey();
            const Cost start=text.size();
            if (name.size()>max_index-base-start) throw std::length_error("table strings");
            const Cost key=symbol_key(name);
            Cost at=key&(capacity-1U);
            while (slots[at].length) at=(at+1U)&(capacity-1U);
            Weight w=weights_[sym.owner.id];
            if (sym.duplicate) w.flags|=multiple;
            slots[at]=Slot{key,start,static_cast<Index>(name.size()),0U,w};
            text.append(name.data(),name.size());
            ++totals_.indexed;
        }
        const Header header{protocol,capacity,base+text.size()};
        std::error_code failure{};
        llvm::raw_fd_ostream stream(file,failure);
        if (failure) throw std::runtime_error("index open failed");
        stream.write(reinterpret_cast<const char*>(&header),sizeof(header));
        stream.write(reinterpret_cast<const char*>(slots.data()),
                     static_cast<std::size_t>(capacity*sizeof(Slot)));
        stream.write(text.data(),text.size());
        stream.close();
        if (stream.has_error()) throw std::runtime_error("index write failed");
    }
};
} // namespace

int main(const int argc,char** argv) {
    try {
        if (argc!=2) throw std::invalid_argument("usage: indexer output.bin < objects.txt");
        Census graph{};
        std::string path{};
        while (std::getline(std::cin,path)) {
            if (path.empty() || path.size()>65536U) throw std::invalid_argument("object path");
            graph.object(path);
        }
        if (!std::cin.eof()) throw std::runtime_error("object list read failed");
        graph.finish(argv[1]);
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr,"%s\n",e.what());
        return 1;
    }
}
