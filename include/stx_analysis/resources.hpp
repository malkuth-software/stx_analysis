#pragma once
namespace stx_analysis {
struct Resources {
    unsigned integer_live{};
    unsigned vector_live{};
    unsigned vector_bits{};
    unsigned issue{};
    unsigned memory{};
    unsigned stores{};
    unsigned heavy{};
    unsigned transform_cost{};
    unsigned load_cost{};
    unsigned store_cost{};
    unsigned multiply_cost{};
    unsigned divide_cost{};
};

#define STX_RESOURCE(name, ...) inline constexpr Resources name{__VA_ARGS__};
#include "resources.def"
#undef STX_RESOURCE
}
