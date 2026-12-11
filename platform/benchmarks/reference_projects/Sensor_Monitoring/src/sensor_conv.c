#include "sensor_conv.h"

int sensor_raw_valid(const sensor_cfg_t *cfg, uint16_t raw)
{
    if (cfg == 0) return 0;
    return (raw >= cfg->raw_min && raw <= cfg->raw_max) ? 1 : 0;
}

sns_status_t sensor_convert(const sensor_cfg_t *cfg, uint16_t raw, float *out)
{
    float span_raw, span_eng;
    if (cfg == 0 || out == 0) return SNS_ERR_NULL;
    if (!sensor_raw_valid(cfg, raw)) return SNS_ERR_RANGE;
    span_raw = (float)(cfg->raw_max - cfg->raw_min);
    span_eng = cfg->eng_max - cfg->eng_min;
    if (span_raw <= 0.0f) return SNS_ERR_RANGE;
    *out = cfg->eng_min + ((float)(raw - cfg->raw_min) / span_raw) * span_eng;
    return SNS_OK;
}
