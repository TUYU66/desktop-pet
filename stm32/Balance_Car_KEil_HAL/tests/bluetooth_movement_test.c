#include <assert.h>
#include "../APP/bluetooth_movement.h"

int main(void)
{
    BluetoothMovement clock = {0};
    BluetoothMovement_Observe(&clock, 100, 0);
    BluetoothMovement_Observe(&clock, 105, 1);
    BluetoothMovement_Observe(&clock, 110, 1);
    BluetoothMovement_Observe(&clock, 115, 0);
    BluetoothMovement_Observe(&clock, 120, 0);
    assert(clock.total_ms == 5);

    BluetoothMovement_Observe(&clock, 125, 1);
    BluetoothMovement_Observe(&clock, 250, 1); /* Missed encoder/IMU samples. */
    BluetoothMovement_Observe(&clock, 255, 1);
    assert(clock.total_ms == 10);

    BluetoothMovement_Observe(&clock, UINT32_MAX - 2, 1);
    BluetoothMovement_Observe(&clock, 2, 1);
    assert(clock.total_ms == 15);
    return 0;
}
