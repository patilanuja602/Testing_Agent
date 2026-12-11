#include "alarm_manager.hpp"

namespace alm {

void AlarmManager::record(std::uint32_t t, int id, AlarmState from, AlarmState to)
{
    history_.push_back({t, id, from, to});
    while (history_.size() > kMaxHistory) history_.pop_front();
}

Result AlarmManager::raise(const std::string &tag, Priority p, std::uint32_t now_ms, int *out_id)
{
    if (tag.empty()) return Result::InvalidArgument;
    for (auto &kv : alarms_) {
        Alarm &a = kv.second;
        if (a.tag == tag && is_active(a.state)) {
            // repeated alarm: count it, escalate priority, suppress rapid repeats
            if (out_id) *out_id = a.id;
            if (now_ms - a.raised_at < kRepeatSuppressMs) return Result::Suppressed;
            a.occurrences++;
            a.raised_at = now_ms;
            if (static_cast<int>(p) > static_cast<int>(a.priority)) a.priority = p;
            return Result::Ok;
        }
    }
    if (alarms_.size() >= kMaxAlarms) return Result::CapacityExceeded;
    Alarm a;
    a.id = next_id_++;
    a.tag = tag;
    a.priority = p;
    a.state = AlarmState::ActiveUnacked;
    a.raised_at = now_ms;
    a.occurrences = 1;
    alarms_[a.id] = a;
    last_raise_ms_ = now_ms;
    record(now_ms, a.id, AlarmState::Inactive, a.state);
    if (out_id) *out_id = a.id;
    return Result::Ok;
}

Result AlarmManager::acknowledge(int id, std::uint32_t now_ms)
{
    auto it = alarms_.find(id);
    if (it == alarms_.end()) return Result::NotFound;
    Alarm &a = it->second;
    if (a.state == AlarmState::ActiveUnacked) {
        record(now_ms, id, a.state, AlarmState::ActiveAcked);
        a.state = AlarmState::ActiveAcked;
        return Result::Ok;
    }
    if (a.state == AlarmState::ClearedUnacked) {
        record(now_ms, id, a.state, AlarmState::Inactive);
        a.state = AlarmState::Inactive;
        return Result::Ok;
    }
    return Result::InvalidTransition;
}

Result AlarmManager::clear(int id, std::uint32_t now_ms)
{
    auto it = alarms_.find(id);
    if (it == alarms_.end()) return Result::NotFound;
    Alarm &a = it->second;
    if (a.state == AlarmState::ActiveAcked) {
        record(now_ms, id, a.state, AlarmState::Inactive);
        a.state = AlarmState::Inactive;
        return Result::Ok;
    }
    if (a.state == AlarmState::ActiveUnacked) {
        record(now_ms, id, a.state, AlarmState::ClearedUnacked);
        a.state = AlarmState::ClearedUnacked;
        return Result::Ok;
    }
    return Result::InvalidTransition;
}

Result AlarmManager::remove_cleared_acked(int id)
{
    auto it = alarms_.find(id);
    if (it == alarms_.end()) return Result::NotFound;
    if (it->second.state != AlarmState::Inactive) return Result::InvalidTransition;
    alarms_.erase(it);
    return Result::Ok;
}

std::vector<Alarm> AlarmManager::query(const EventFilter &f) const
{
    std::vector<Alarm> out;
    for (const auto &kv : alarms_)
        if (matches(f, kv.second)) out.push_back(kv.second);
    return out;
}

std::size_t AlarmManager::active_count() const
{
    std::size_t n = 0;
    for (const auto &kv : alarms_) if (is_active(kv.second.state)) n++;
    return n;
}

const Alarm *AlarmManager::get(int id) const
{
    auto it = alarms_.find(id);
    return it == alarms_.end() ? nullptr : &it->second;
}
}  // namespace alm
