#pragma once
#include "alarm.hpp"

namespace alm {

struct EventFilter {
    Priority min_priority = Priority::Low;
    bool only_unacked = false;
    std::string tag_prefix;      // empty = match all
    bool include_cleared = true;
};

bool matches(const EventFilter &f, const Alarm &a);
}  // namespace alm
