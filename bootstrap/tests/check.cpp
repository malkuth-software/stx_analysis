#include <cstdint>
#include <cstdio>

using Word=std::uint32_t;
extern "C" Word body(Word,Word,const Word*,Word*) noexcept;
extern "C" Word recursive(Word) noexcept;
extern "C" void ordered(Word*,Word*) noexcept;

namespace {
[[nodiscard]] Word leaf(const Word x,const Word y) {
    const Word value=(y*17U)*(x*8U)-(y+9U);
    return value;
}

[[nodiscard]] bool test(const Word x,const Word y,const Word q) {
    const Word a=leaf(x,y);
    const Word c=leaf(a^x,y*17U);
    const Word written=((x*31U)^y)*c;
    Word slot=0U;
    const Word separate=body(x,y,&q,&slot);
    const Word wanted=q<y?q+2U*c:q;
    if (slot!=written || separate!=wanted) return false;
    slot=q;
    const Word together=body(x,y,&slot,&slot);
    const Word self=written<y?written+2U*c:written;
    if (slot!=written || together!=self) return false;
    Word first=x;
    Word second=y;
    ordered(&first,&second);
    return first==x+3U && second==first;
}
} // namespace

int main() {
    Word state=1U;
    for (Word i=0U;i<100000U;++i) {
        const Word x=state;
        state=state*1664525U+1013904223U;
        if (!test(x,state,i*7919U)) return 1;
    }
    for (Word n=0U;n<32U;++n) {
        if (recursive(n)!=7U+n*(n+1U)/2U) return 2;
    }
    std::puts("100000 overlapping and distinct inputs, ordering and recursion checked");
    return 0;
}
