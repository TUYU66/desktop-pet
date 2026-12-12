#include "app.h"
#include "app_runtime.h"
#include "ChassisLink/chassis_link.h"
void app_user(void)
{
    static uint32_t last_upload;
    uint32_t now;
    AppRuntime_ActionPoll();
    ChassisLink_Poll();
    /* An app telemetry frame takes about 50 ms on the 9600 baud UART.
     * Leave room for control replies and the ESP32's shared transmit task. */
    now = HAL_GetTick();
    if ((uint32_t)(now - last_upload) >= 200U) {
        last_upload = now;
        SendAutoUp();
    }
}
