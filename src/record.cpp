// For an isolated single-threaded trace executable. No loading in a service.
// Captures the first invocation. File descriptor 2 is the dedicated event sink.
// Emit only integer virtual addresses. Keep trace output private.
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

namespace {
[[noreturn]] void trace_failure(const int code, const char* message) noexcept {
    std::fputs(message, stderr);
    std::fflush(stderr);
    std::fputs("stx-record failed, discard partial trace\n", stdout);
    std::fflush(stdout);
    std::_Exit(code); // std-rules: allow(bare-termination) Dedicated trace process. No unwind through the inserted hook after either sink fails.
}
}

extern "C" void stx_record(const std::uint32_t tag, const std::uint32_t index,
                           const std::uint64_t address) noexcept {
    static bool entered = false;
    static bool done = false;
    static unsigned count = 0;
    if (done) return;
    if (tag == 0U) {
        if (entered) {
            done = true;
            return;
        }
        entered = true;
    }
    if (count == 1000000U) trace_failure(3, "trace event limit\n");
    ++count;
    const int bytes = std::fprintf(stderr, "%" PRIu32 " %" PRIu32 " %" PRIu64 "\n", tag, index, address);
    if (bytes < 0) trace_failure(4, "trace write failed\n");
}
