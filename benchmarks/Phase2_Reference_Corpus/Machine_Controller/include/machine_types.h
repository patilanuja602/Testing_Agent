#ifndef MACHINE_TYPES_H
#define MACHINE_TYPES_H
#include <stdint.h>

typedef enum { MS_IDLE = 0, MS_STARTING, MS_RUNNING, MS_STOPPING, MS_FAULT } machine_state_t;
typedef enum { MODE_MANUAL = 0, MODE_AUTO } machine_mode_t;
typedef enum { CMD_NONE = 0, CMD_START, CMD_STOP, CMD_RESET, CMD_SET_MODE_AUTO, CMD_SET_MODE_MANUAL } machine_cmd_t;
typedef enum { MC_OK = 0, MC_ERR_NULL = -1, MC_ERR_INTERLOCK = -2, MC_ERR_INVALID = -3, MC_ERR_ESTOP = -4, MC_ERR_MODE = -5 } mc_result_t;

#define FAULT_NONE        0x00u
#define FAULT_ESTOP       0x01u
#define FAULT_OVERTEMP    0x02u
#define FAULT_GUARD_OPEN  0x04u
#define FAULT_START_TMO   0x08u

#define STARTUP_TIMEOUT_TICKS 50u
#define STOP_TIMEOUT_TICKS    30u

typedef struct {
    uint8_t estop_pressed;
    uint8_t guard_closed;
    int16_t temperature_c;
    uint8_t motor_ready;
    uint8_t auto_permit;
} machine_inputs_t;

typedef struct {
    machine_state_t state;
    machine_mode_t  mode;
    uint8_t  fault_flags;
    uint16_t ticks_in_state;
    uint8_t  motor_on;
    uint8_t  restart_lockout;
} machine_t;
#endif
