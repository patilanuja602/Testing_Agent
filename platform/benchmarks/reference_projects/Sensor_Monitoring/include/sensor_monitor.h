#ifndef SENSOR_MONITOR_H
#define SENSOR_MONITOR_H
#include "sensor_types.h"
void sensor_monitor_init(void);
sns_status_t sensor_channel_setup(uint8_t ch, const sensor_cfg_t *cfg);
sns_status_t sensor_submit(uint8_t ch, uint16_t raw, uint32_t now_ms);
sns_status_t sensor_check_timeout(uint8_t ch, uint32_t now_ms);
void sensor_set_connected(uint8_t ch, uint8_t connected);
sns_status_t sensor_get_filtered(uint8_t ch, float *out);
alarm_level_t sensor_get_alarm(uint8_t ch);
uint8_t sensor_fault_count(uint8_t ch);
#endif
