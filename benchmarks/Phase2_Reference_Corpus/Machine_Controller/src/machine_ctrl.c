#include <string.h>
#include "machine_ctrl.h"
#include "interlock.h"

void machine_init(machine_t *m)
{
    if (m == 0) return;
    memset(m, 0, sizeof(*m));
    m->state = MS_IDLE;
    m->mode = MODE_MANUAL;
}

static void enter_state(machine_t *m, machine_state_t s)
{
    m->state = s;
    m->ticks_in_state = 0;
}

static void enter_fault(machine_t *m, uint8_t flags)
{
    m->fault_flags |= flags;
    m->motor_on = 0;
    m->restart_lockout = 1;
    enter_state(m, MS_FAULT);
}

mc_result_t machine_command(machine_t *m, machine_cmd_t cmd, const machine_inputs_t *in)
{
    if (m == 0 || in == 0) return MC_ERR_NULL;
    if (in->estop_pressed) {
        enter_fault(m, FAULT_ESTOP);
        return MC_ERR_ESTOP;
    }
    switch (cmd) {
    case CMD_START:
        if (m->state != MS_IDLE) return MC_ERR_INVALID;
        if (m->restart_lockout) return MC_ERR_INTERLOCK;
        if (!interlock_start_permitted(in, m->mode)) return MC_ERR_INTERLOCK;
        enter_state(m, MS_STARTING);
        return MC_OK;
    case CMD_STOP:
        if (m->state == MS_RUNNING || m->state == MS_STARTING) {
            enter_state(m, MS_STOPPING);
            return MC_OK;
        }
        return MC_ERR_INVALID;
    case CMD_RESET:
        if (m->state != MS_FAULT) return MC_ERR_INVALID;
        if (interlock_evaluate(in) != FAULT_NONE) return MC_ERR_INTERLOCK;
        m->fault_flags = FAULT_NONE;
        m->restart_lockout = 0;
        enter_state(m, MS_IDLE);
        return MC_OK;
    case CMD_SET_MODE_AUTO:
        if (m->state != MS_IDLE) return MC_ERR_MODE;
        m->mode = MODE_AUTO;
        return MC_OK;
    case CMD_SET_MODE_MANUAL:
        if (m->state != MS_IDLE) return MC_ERR_MODE;
        m->mode = MODE_MANUAL;
        return MC_OK;
    default:
        return MC_ERR_INVALID;
    }
}

void machine_tick(machine_t *m, const machine_inputs_t *in)
{
    uint8_t f;
    if (m == 0 || in == 0) return;
    f = interlock_evaluate(in);
    if (m->state != MS_IDLE && m->state != MS_FAULT && f != FAULT_NONE) {
        enter_fault(m, f);
        return;
    }
    if (m->ticks_in_state < 0xFFFFu) m->ticks_in_state++;
    switch (m->state) {
    case MS_STARTING:
        if (in->motor_ready) {
            m->motor_on = 1;
            enter_state(m, MS_RUNNING);
        } else if (m->ticks_in_state >= STARTUP_TIMEOUT_TICKS) {
            enter_fault(m, FAULT_START_TMO);
        }
        break;
    case MS_STOPPING:
        if (m->ticks_in_state >= STOP_TIMEOUT_TICKS) {
            m->motor_on = 0;
            enter_state(m, MS_IDLE);
        }
        break;
    default:
        break;
    }
}

const char *machine_state_name(machine_state_t s)
{
    switch (s) {
    case MS_IDLE: return "IDLE";
    case MS_STARTING: return "STARTING";
    case MS_RUNNING: return "RUNNING";
    case MS_STOPPING: return "STOPPING";
    case MS_FAULT: return "FAULT";
    }
    return "UNKNOWN";
}
