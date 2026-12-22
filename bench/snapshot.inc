// Inserted only in a disposable translation unit for a single measured
// revision. Keep every part writer and reader, including drawn facts.
if (::timing::use_batch) {
    const std::vector<ItemEntry> entries = item_entries();
    std::vector<Item> captured{};
    captured.reserve(entries.size());
    for (std::size_t index = 0; index < entries.size(); ++index) {
        const ItemEntry& entry = entries[index];
        PartGeometryBuffer buffer{};
        buffer.count = std::min(anatomy().item_systems.front().parts.size(), maximum_control_parts);
        const std::span<PartGeometry> writable(buffer.geometry.data(), buffer.count);
        const ItemParts all_parts = entry_parts(entry);
        write_item_parts(anatomy().item_systems.front(), property_list_item_part_fields, all_parts, writable);
        Item row_record{};
        row_record.index = index;
        if (entry.group) {
            row_record.stable_id = (*impl_).groups[entry.group_index].stable_id;
        } else {
            row_record.stable_id = (*impl_).spec((*impl_).rows[entry.row_index]).stable_id;
        }
        read_item_parts(anatomy().item_systems.front(), property_list_item_part_fields, buffer.parts(), row_record.parts);
        AnatomyStateSet states{};
        // INSERT_UNCHANGED_STATE_LOGIC
        read_states(property_list_item_state_fields, states, row_record.states);
        row_record.states.group_header = states.contains(group_header_item_state);
        captured.push_back(row_record);
    }
    return captured;
}
