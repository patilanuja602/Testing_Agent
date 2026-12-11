#ifndef MACHINE_CTRL_H
#define MACHINE_CTRL_H
#include "machine_types.h"
void machine_init(machine_t *m);
mc_result_t machine_command(machine_t *m, machine_cmd_t cmd, const machine_inputs_t *in);
void machine_tick(machine_t *m, const machine_inputs_t *in);
const char *machine_state_name(machine_state_t s);
#endif
