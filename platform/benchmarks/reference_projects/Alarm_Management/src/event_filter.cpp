#include "event_filter.hpp"

namespace alm {
bool matches(const EventFilter &f, const Alarm &a)
{
    if (static_cast<int>(a.priority) < static_cast<int>(f.min_priority)) return false;
    if (f.only_unacked && a.state != AlarmState::ActiveUnacked && a.state != AlarmState::ClearedUnacked) return false;
    if (!f.include_cleared && a.state == AlarmState::ClearedUnacked) return false;
    if (!f.tag_prefix.empty() && a.tag.compare(0, f.tag_prefix.size(), f.tag_prefix) != 0) return false;
    return true;
}
}  // namespace alm
