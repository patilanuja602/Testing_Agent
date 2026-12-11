#include "unity.h"
#include "machine_ctrl.h"
#include "interlock.h"

static machine_t m;
static machine_inputs_t ok = {0, 1, 25, 0, 1};

void setUp(void) { machine_init(&m); ok.motor_ready = 0; ok.temperature_c = 25; ok.guard_closed = 1; ok.estop_pressed = 0; ok.auto_permit = 1; }
void tearDown(void) {}

void test_temp_boundary(void) { ok.temperature_c = 85; TEST_ASSERT_EQUAL(0, interlock_evaluate(&ok)); ok.temperature_c = 86; TEST_ASSERT_EQUAL(FAULT_OVERTEMP, interlock_evaluate(&ok)); }
void test_guard_open_flag(void) { ok.guard_closed = 0; TEST_ASSERT_EQUAL(FAULT_GUARD_OPEN, interlock_evaluate(&ok)); }
void test_auto_requires_permit(void) { ok.motor_ready = 1; ok.auto_permit = 0; TEST_ASSERT_EQUAL(0, interlock_start_permitted(&ok, MODE_AUTO)); TEST_ASSERT_EQUAL(1, interlock_start_permitted(&ok, MODE_MANUAL)); }
void test_start_from_idle(void) { ok.motor_ready = 1; TEST_ASSERT_EQUAL(MC_OK, machine_command(&m, CMD_START, &ok)); TEST_ASSERT_EQUAL(MS_STARTING, m.state); machine_tick(&m, &ok); TEST_ASSERT_EQUAL(MS_RUNNING, m.state); }
void test_start_rejected_when_running(void) { ok.motor_ready = 1; machine_command(&m, CMD_START, &ok); machine_tick(&m, &ok); TEST_ASSERT_EQUAL(MC_ERR_INVALID, machine_command(&m, CMD_START, &ok)); }
void test_estop_faults(void) { ok.estop_pressed = 1; TEST_ASSERT_EQUAL(MC_ERR_ESTOP, machine_command(&m, CMD_STOP, &ok)); TEST_ASSERT_EQUAL(MS_FAULT, m.state); }
void test_reset_needs_healthy_interlocks(void) {
    ok.estop_pressed = 1; machine_command(&m, CMD_START, &ok); ok.estop_pressed = 0; ok.guard_closed = 0;
    TEST_ASSERT_EQUAL(MC_ERR_INTERLOCK, machine_command(&m, CMD_RESET, &ok));
    ok.guard_closed = 1; TEST_ASSERT_EQUAL(MC_OK, machine_command(&m, CMD_RESET, &ok)); TEST_ASSERT_EQUAL(MS_IDLE, m.state);
}
void test_restart_lockout(void) { m.restart_lockout = 1; ok.motor_ready = 1; TEST_ASSERT_EQUAL(MC_ERR_INTERLOCK, machine_command(&m, CMD_START, &ok)); }
void test_startup_timeout(void) { int i; ok.motor_ready = 1; machine_command(&m, CMD_START, &ok); ok.motor_ready = 0; for (i = 0; i < 49; i++) machine_tick(&m, &ok); TEST_ASSERT_EQUAL(MS_STARTING, m.state); machine_tick(&m, &ok); TEST_ASSERT_EQUAL(MS_FAULT, m.state); TEST_ASSERT_TRUE(m.fault_flags & FAULT_START_TMO); }

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_temp_boundary); RUN_TEST(test_guard_open_flag); RUN_TEST(test_auto_requires_permit); RUN_TEST(test_start_from_idle);
    RUN_TEST(test_start_rejected_when_running); RUN_TEST(test_estop_faults); RUN_TEST(test_reset_needs_healthy_interlocks);
    RUN_TEST(test_restart_lockout); RUN_TEST(test_startup_timeout);
    return UNITY_END();
}
