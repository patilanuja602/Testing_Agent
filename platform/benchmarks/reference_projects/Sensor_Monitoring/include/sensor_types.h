#ifndef SENSOR_TYPES_H
#define SENSOR_TYPES_H
#include <stdint.h>

#define SENSOR_MAX_CHANNELS 4
#define SENSOR_FILTER_DEPTH 4
#define SENSOR_TIMEOUT_MS   500u

typedef enum {
    SNS_OK = 0,
    SNS_ERR_NULL = -1,
    SNS_ERR_RANGE = -2,
    SNS_ERR_DISCONNECTED = -3,
    SNS_ERR_TIMEOUT = -4,
    SNS_ERR_CHANNEL = -5
} sns_status_t;

typedef enum { ALM_NONE = 0, ALM_LOW, ALM_HIGH, ALM_FAULT } alarm_level_t;

typedef struct {
    uint16_t raw_min;      /* valid raw ADC range */
    uint16_t raw_max;
    float    eng_min;      /* engineering units at raw_min */
    float    eng_max;
    float    alarm_low;
    float    alarm_high;
    float    hysteresis;
} sensor_cfg_t;

typedef struct {
    sensor_cfg_t cfg;
    float    window[SENSOR_FILTER_DEPTH];
    uint8_t  count;
    uint8_t  head;
    uint32_t last_update_ms;
    uint8_t  connected;
    uint8_t  fault_count;
    alarm_level_t alarm;
    float    last_value;
} sensor_channel_t;
#endif
