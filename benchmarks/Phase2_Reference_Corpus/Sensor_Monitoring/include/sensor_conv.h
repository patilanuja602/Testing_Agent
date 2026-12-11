#ifndef SENSOR_CONV_H
#define SENSOR_CONV_H
#include "sensor_types.h"
/* Convert raw ADC counts to engineering units (linear). */
sns_status_t sensor_convert(const sensor_cfg_t *cfg, uint16_t raw, float *out);
int sensor_raw_valid(const sensor_cfg_t *cfg, uint16_t raw);
#endif
