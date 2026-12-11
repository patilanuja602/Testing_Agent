#pragma once
#include <deque>
#include <map>
#include <vector>
#include "alarm.hpp"
#include "event_filter.hpp"

namespace alm {

struct HistoryEntry { std::uint32_t time; int alarm_id; AlarmState from; AlarmState to; };

class AlarmManager {
public:
    static constexpr std::size_t kMaxAlarms = 8;
    static constexpr std::size_t kMaxHistory = 5;
    static constexpr std::uint32_t kRepeatSuppressMs = 1000;

    Result raise(const std::string &tag, Priority p, std::uint32_t now_ms, int *out_id = nullptr);
    Result acknowledge(int id, std::uint32_t now_ms);
    Result clear(int id, std::uint32_t now_ms);
    Result remove_cleared_acked(int id);
    std::vector<Alarm> query(const EventFilter &f) const;
    std::size_t active_count() const;
    const std::deque<HistoryEntry> &history() const { return history_; }
    const Alarm *get(int id) const;
private:
    void record(std::uint32_t t, int id, AlarmState from, AlarmState to);
    std::map<int, Alarm> alarms_;
    std::deque<HistoryEntry> history_;
    std::uint32_t last_raise_ms_ = 0;
    int next_id_ = 1;
};
}  // namespace alm
