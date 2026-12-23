#pragma once
#include "network.hpp"
#include <bit>
#include <cstring>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string_view>
#include <type_traits>

namespace stx_boot {
// Private, native-endian feedback for matching tools in one experiment.
// A slot is occupied only if length is nonzero. Hash probes always end
// in a full, length-checked symbol comparison.
struct Header {
    Cost magic{};
    Cost capacity{};
    Cost bytes{};
};
struct Slot {
    Cost hash{};
    Cost offset{};
    Index length{};
    Index reserved{};
    Weight cost{};
};
constexpr Cost protocol=0x535458424f4f5401ULL;
constexpr Cost max_index=Cost{1}<<31U;
static_assert(std::is_trivially_copyable_v<Slot>);
static_assert(sizeof(Header)==24U && sizeof(Slot)==56U);

[[nodiscard]] inline Cost symbol_key(const std::string_view name) noexcept {
    Cost key=14695981039346656037ULL;
    for (const char c : name) {
        key^=static_cast<unsigned char>(c);
        key*=1099511628211ULL;
    }
    return key;
}

class View final {
public:
    explicit View(const std::string_view bytes) : bytes_(bytes) {
        if (bytes.size()<sizeof(Header) || bytes.size()>max_index)
            throw std::invalid_argument("bad index size");
        Header header{};
        std::memcpy(&header,bytes.data(),sizeof(Header));
        if (header.magic!=protocol || !std::has_single_bit(header.capacity) ||
            header.bytes!=bytes.size() || header.capacity>(bytes.size()-sizeof(Header))/sizeof(Slot))
            throw std::invalid_argument("bad index header");
        mask_=header.capacity-1U;
        strings_=sizeof(Header)+header.capacity*sizeof(Slot);
    }

    [[nodiscard]] std::optional<Weight> lookup(const std::string_view name) const noexcept {
        if (name.empty()) return std::nullopt;
        const Cost hash=symbol_key(name);
        Cost place=hash&mask_;
        for (Cost i=0;i<=mask_;++i) {
            Slot slot{};
            const Cost at=sizeof(Header)+place*sizeof(Slot);
            std::memcpy(&slot,bytes_.data()+at,sizeof(Slot));
            if (!slot.length) return std::nullopt;
            if (slot.offset>bytes_.size()-strings_ ||
                slot.length>bytes_.size()-strings_-slot.offset) return std::nullopt;
            if (slot.hash==hash && slot.length==name.size() &&
                bytes_.substr(strings_+slot.offset,slot.length)==name) return slot.cost;
            place=(place+1U)&mask_;
        }
        return std::nullopt;
    }
private:
    std::string_view bytes_{};
    Cost mask_{};
    Cost strings_{};
};
} // namespace stx_boot
