// Internal bridge for the inspector. One bounded decimal record per run.
// No paths, addresses, machine-specific flags or executable data are read.
#include <stx_analysis/placement.hpp>
#include <array>
#include <charconv>
#include <cstdio>
#include <string_view>

namespace {
using namespace stx_analysis;

struct Reader {
    const char* cursor{};
    const char* end{};

    void spaces() {
        while (cursor != end && (*cursor == ' ' || *cursor == '\n')) ++cursor;
    }

    [[nodiscard]] bool number(unsigned& value) {
        spaces();
        const std::from_chars_result parsed = std::from_chars(cursor,end,value);
        if (parsed.ec != std::errc{}) return false;
        cursor = parsed.ptr;
        return true;
    }
};

[[nodiscard]] bool decode(Reader& input, Boundary& out) {
    if (!input.number(out.count) || out.count == 0U || out.count > maximum_rows ||
        !input.number(out.independent_finish)) return false;
    for (unsigned i = 0; i < out.count; ++i) {
        Operation& row = out.rows[i];
        unsigned mask = 0;
        unsigned kind = 0;
        if (!input.number(mask) || !input.number(kind) || kind > 4U ||
            !input.number(row.duration) || !input.number(row.arrival) ||
            !input.number(row.suffix)) return false;
        row.predecessors = mask;
        row.service = static_cast<Service>(kind);
    }
    input.spaces();
    const bool complete = input.cursor == input.end;
    return complete;
}
}

int main(const int argc, char** argv) {
    if (argc != 2) return 2;
    const std::string_view name(argv[1]);
    if (name != "arm64" && name != "x86_64") return 2;
    const Resources& budget = name == "arm64" ? arm64 : x86_64;
    std::array<char,4096> input{};
    const std::size_t length = std::fread(input.data(),1,input.size(),stdin);
    if (length == input.size() || std::ferror(stdin) != 0) return 2;
    Reader reader{input.data(),input.data() + length};
    Boundary facts{};
    if (!decode(reader,facts)) return 2;
    Placement result{};
    if (!project(facts,budget,result)) {
        std::puts("conflict");
        return 0;
    }
    std::printf("%u",result.finish);
    for (unsigned i = 0; i < facts.count; ++i) std::printf(" %u",result.issue[i]);
    std::putchar('\n');
    const int status = std::fflush(stdout);
    if (status != 0) return 1;
    return 0;
}
