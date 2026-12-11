#include "alarm.hpp"

namespace alm {
const char *to_string(AlarmState s)
{
    switch (s) {
    case AlarmState::Inactive: return "INACTIVE";
    case AlarmState::ActiveUnacked: return "ACTIVE_UNACKED";
    case AlarmState::ActiveAcked: return "ACTIVE_ACKED";
    case AlarmState::ClearedUnacked: return "CLEARED_UNACKED";
    }
    return "?";
}

bool is_active(AlarmState s)
{
    return s == AlarmState::ActiveUnacked || s == AlarmState::ActiveAcked;
}
}  // namespace alm
