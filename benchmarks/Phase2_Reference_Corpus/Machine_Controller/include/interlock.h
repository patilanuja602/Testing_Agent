#ifndef INTERLOCK_H
#define INTERLOCK_H
#include "machine_types.h"
#define MAX_SAFE_TEMP_C 85
/* returns bitmask of FAULT_* conditions currently violated */
uint8_t interlock_evaluate(const machine_inputs_t *in);
int interlock_start_permitted(const machine_inputs_t *in, machine_mode_t mode);
#endif
