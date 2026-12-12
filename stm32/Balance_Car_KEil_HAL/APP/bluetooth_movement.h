#ifndef BLUETOOTH_MOVEMENT_H
#define BLUETOOTH_MOVEMENT_H

#include <stdint.h>

typedef struct {
    uint32_t total_ms;
    uint32_t sample_ms;
    uint8_t moving;
} BluetoothMovement;

static inline void BluetoothMovement_Observe(volatile BluetoothMovement *movement,
                                              uint32_t now, uint8_t moving)
{
    uint32_t elapsed = now - movement->sample_ms;
    /* Count intervals bounded by two valid samples. A missed IMU period
     * must not turn a sensor outage into movement time. */
    if (moving && movement->moving && elapsed <= 50U)
        movement->total_ms += elapsed;
    movement->sample_ms = now;
    movement->moving = moving;
}

#endif
