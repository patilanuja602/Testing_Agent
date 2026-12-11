#include <gtest/gtest.h>
#include "alarm_manager.hpp"
using namespace alm;

TEST(Alarm, RaiseEmptyTagInvalid) { AlarmManager m; EXPECT_EQ(m.raise("", Priority::Low, 0), Result::InvalidArgument); }
TEST(Alarm, RaiseAckClear) { AlarmManager m; int id; ASSERT_EQ(m.raise("T1", Priority::High, 0, &id), Result::Ok); EXPECT_EQ(m.acknowledge(id, 1), Result::Ok); EXPECT_EQ(m.clear(id, 2), Result::Ok); EXPECT_EQ(m.get(id)->state, AlarmState::Inactive); }
TEST(Alarm, ClearThenAck) { AlarmManager m; int id; m.raise("T1", Priority::High, 0, &id); m.clear(id, 1); EXPECT_EQ(m.get(id)->state, AlarmState::ClearedUnacked); EXPECT_EQ(m.acknowledge(id, 2), Result::Ok); EXPECT_EQ(m.get(id)->state, AlarmState::Inactive); }
TEST(Alarm, DoubleAckInvalid) { AlarmManager m; int id; m.raise("T1", Priority::Low, 0, &id); m.acknowledge(id, 1); EXPECT_EQ(m.acknowledge(id, 2), Result::InvalidTransition); }
TEST(Alarm, RepeatSuppressionBoundary) { AlarmManager m; int id; m.raise("T1", Priority::Low, 0, &id); EXPECT_EQ(m.raise("T1", Priority::Low, 999), Result::Suppressed); EXPECT_EQ(m.raise("T1", Priority::Low, 1000), Result::Ok); EXPECT_EQ(m.get(id)->occurrences, 2u); }
TEST(Alarm, RepeatEscalatesPriority) { AlarmManager m; int id; m.raise("T1", Priority::Low, 0, &id); m.raise("T1", Priority::Critical, 5000); EXPECT_EQ(m.get(id)->priority, Priority::Critical); }
TEST(Alarm, CapacityLimit) { AlarmManager m; for (int i = 0; i < 8; i++) ASSERT_EQ(m.raise("T" + std::to_string(i), Priority::Low, 0), Result::Ok); EXPECT_EQ(m.raise("X", Priority::Low, 0), Result::CapacityExceeded); }
TEST(Alarm, HistoryBounded) { AlarmManager m; for (int i = 0; i < 7; i++) m.raise("T" + std::to_string(i), Priority::Low, 0); EXPECT_EQ(m.history().size(), 5u); }
TEST(Alarm, RemoveActiveRejected) { AlarmManager m; int id; m.raise("T1", Priority::Low, 0, &id); EXPECT_EQ(m.remove_cleared_acked(id), Result::InvalidTransition); }
TEST(Filter, MinPriorityInclusive) { Alarm a; a.priority = Priority::High; EventFilter f; f.min_priority = Priority::High; EXPECT_TRUE(matches(f, a)); }
TEST(Filter, ExcludeCleared) { Alarm a; a.priority = Priority::High; a.state = AlarmState::ClearedUnacked; EventFilter f; f.include_cleared = false; EXPECT_FALSE(matches(f, a)); }
