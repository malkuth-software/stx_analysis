// Exercise public seams that reach work in the separately recompiled objects.
// Both executables print only stable observable results. No native host is
// created and the comparisons exclude rendering and attached-window events.
#include <gui_forms/controls/flex_panel.hpp>
#include <gui_forms/controls/help_book_viewer.hpp>
#include <gui_forms/controls/label.hpp>
#include <gui_forms/controls/list_view.hpp>
#include <gui_forms/controls/masked_text_box.hpp>
#include <array>
#include <cstdio>
#include <memory>
#include <stdexcept>
#include <vector>

namespace {
using namespace gui_forms;

void fields() {
    const std::shared_ptr<FlexPanel> panel = make_control<FlexPanel>(StableId("fields"));
    const std::shared_ptr<Label> lead = make_control<Label>(StableId("label"), "Number");
    const std::shared_ptr<MaskedTextBox> box = make_control<MaskedTextBox>(StableId("number"), "0000");
    (*panel).add_child(lead);
    (*panel).add_child(box);
    const RelativePointerGrant result = (*panel).request_relative_pointer();
    if (result.result != RelativePointerResult::detached) throw std::logic_error("unexpected grant");
    for (unsigned i = 0; i < 16U; ++i) {
        (*panel).pair_children(lead, box);
        if ((*panel).pair_subject(*lead) != box || (*panel).pair_lead(*box) != lead)
            throw std::logic_error("incorrect pair");
        const MaskEditResult placement = (*box).place_text("4210");
        static_cast<void>(placement);
        if (!(*box).mask_completed() || !(*box).mask_full()) throw std::logic_error("incomplete mask");
        (*box).clear();
        if ((*box).mask_completed()) throw std::logic_error("cleared mask");
        if (!(*panel).remove_pair(*box) || (*panel).remove_pair(*lead)) throw std::logic_error("pair removal");
    }
    (*panel).dispose();
    std::puts("detached pointer refused, 16 pair and mask round trips");
}

void columns() {
    const std::shared_ptr<ListView> view = make_control<ListView>(StableId("columns"));
    (*view).set_columns({ListViewColumn{.stable_id="a", .text="A", .width=80.0},
                         ListViewColumn{.stable_id="b", .text="B", .width=120.0},
                         ListViewColumn{.stable_id="c", .text="C", .width=160.0}});
    (*view).set_items({ListViewItem{.stable_id="first", .text="One", .sub_items={"Left","Right"}},
                       ListViewItem{.stable_id="second", .text="Two", .sub_items={"Up","Down"}}});
    constexpr std::array<double,8> widths{1.0,40.0,79.0,80.0,81.0,150.0,280.0,640.0};
    std::size_t largest = 0;
    for (const double width : widths) {
        (*view).arrange(Rect{0.0,0.0,width,260.0});
        const std::vector<SemanticNode> visible = (*view).semantic_virtual_children();
        if (visible.size() > largest) largest = visible.size();
        std::printf("%.0f %zu",width,visible.size());
        for (const SemanticNode& child : visible) std::printf(" %s",child.stable_id.c_str());
        std::putchar('\n');
    }
    if (largest == 0U) throw std::logic_error("empty semantic table");
    (*view).dispose();
}
}

int main() {
    try {
        fields();
        columns();
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr,"%s\n",error.what());
        return 1;
    }
}
