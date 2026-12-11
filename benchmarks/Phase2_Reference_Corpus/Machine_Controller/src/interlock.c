#include "interlock.h"

uint8_t interlock_evaluate(const machine_inputs_t *in)
{
    uint8_t f = FAULT_NONE;
    if (in == 0) return FAULT_ESTOP;
    if (in->estop_pressed) f |= FAULT_ESTOP;
    if (in->temperature_c > MAX_SAFE_TEMP_C) f |= FAULT_OVERTEMP;
    if (!in->guard_closed) f |= FAULT_GUARD_OPEN;
    return f;
}

int interlock_start_permitted(const machine_inputs_t *in, machine_mode_t mode)
{
    if (in == 0) return 0;
    if (interlock_evaluate(in) != FAULT_NONE) return 0;
    if (!in->motor_ready) return 0;
    if (mode == MODE_AUTO && !in->auto_permit) return 0;
    return 1;
}
