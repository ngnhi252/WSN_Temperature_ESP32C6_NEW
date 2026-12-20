#ifndef WSN_ALARM_H
#define WSN_ALARM_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Canh bao nguong co hysteresis: bat khi ngoai [low, high], chi tat khi vao lai [low + hyst, high - hyst]. */
typedef struct {
    float low;
    float high;
    float hyst;
    bool  active;
} wsn_alarm_t;

void wsn_alarm_init(wsn_alarm_t *a, float low, float high, float hyst);
bool wsn_alarm_update(wsn_alarm_t *a, float temp_c);   // tra ve trang thai canh bao sau khi cap nhat

#ifdef __cplusplus
}
#endif

#endif // WSN_ALARM_H
