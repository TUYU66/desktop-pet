package com.xiaozhi.modules.device.controller;

import com.xiaozhi.common.result.Result;
import com.xiaozhi.modules.device.entity.DeviceEntity;
import com.xiaozhi.modules.device.service.DeviceService;
import com.xiaozhi.modules.reminder.ReminderStore;
import com.xiaozhi.modules.security.config.CurrentUser;
import com.xiaozhi.modules.user.entity.UserEntity;
import jakarta.annotation.Resource;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpMethod;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;
import java.time.Duration;
import org.springframework.web.bind.annotation.*;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/xiaozhi/api/devices")
public class DeviceController {

    @Resource
    private DeviceService deviceService;

    @Resource private WebClient webClient;
    @Resource private ReminderStore reminders;
    @Value("${xiaozhi.python-server.base-url:http://localhost:8004}")
    private String pythonBaseUrl;

    @Value("${XIAOZHI_DEVICE_SERVICE_KEY:}") private String panelKey;

    @GetMapping("/panel")
    public Mono<Result<Object>> panel(@RequestParam(required=false) String deviceId) {
        return forwardPanel(HttpMethod.GET, deviceId, null);
    }

    @GetMapping("/connections")
    public Mono<Result<List<String>>> connections() {
        return forwardPanel(HttpMethod.GET, null, null, "/list")
            .map(response -> {
                if (response.getCode() != 0) return Result.<List<String>>error(response.getMsg());
                if (!(response.getData() instanceof List<?> devices)) return Result.<List<String>>error("设备连接状态不可用");
                List<String> ids = new ArrayList<>();
                for (var device : devices) {
                    if (!(device instanceof Map<?, ?> entry) || !(entry.get("deviceId") instanceof String id) || id.isBlank())
                        return Result.<List<String>>error("设备连接状态不可用");
                    ids.add(id);
                }
                return Result.ok(ids);
            })
            .timeout(Duration.ofSeconds(3))
            .onErrorReturn(Result.error("设备连接状态不可用"));
    }
    @GetMapping("/growth")
    public Mono<Result<Object>> growth() {
        return forwardPanel(HttpMethod.GET, null, null, "/growth");
    }

    @GetMapping("/growth/bluetooth")
    public Mono<Result<Object>> bluetoothGrowth() {
        return forwardPanel(HttpMethod.GET, null, null, "/growth/bluetooth");
    }

    @GetMapping("/companion-experience")
    public Mono<Result<Object>> companionExperience(@CurrentUser UserEntity user) {
        if (user == null) return Mono.just(Result.error(401, "未登录"));
        return Mono.fromCallable(() -> {
            reminders.requireOwner(user.getId());
            return reminders.spokenReminderCount(user.getId());
        }).subscribeOn(Schedulers.boundedElastic())
            .flatMap(count -> forwardPanel(HttpMethod.GET, null, null, "/companion-experience")
                .map(activity -> {
                    if (activity.getCode() != 0) return activity;
                    if (activity.getData() == null) return Result.error("陪伴经历数据暂不可用");
                    return Result.<Object>ok(Map.of("activity", activity.getData(), "reminders", count));
                }))
            .onErrorResume(IllegalArgumentException.class, error -> Mono.just(Result.error(400, error.getMessage())));
    }
    @GetMapping("/mode")
    public Mono<Result<Object>> mode() {
        return forwardPanel(HttpMethod.GET, null, null, "/mode");
    }

    @GetMapping("/study")
    public Mono<Result<Object>> study() {
        return forwardPanel(HttpMethod.GET, null, null, "/study");
    }

    @PostMapping("/study")
    public Mono<Result<Object>> updateStudy(@RequestBody Map<String,Object> body) {
        return forwardPanel(HttpMethod.POST, null, body, "/study");
    }

    @PutMapping("/mode")
    public Mono<Result<Object>> setMode(@RequestBody Map<String,Object> body) {
        return forwardPanel(HttpMethod.PUT, null, body, "/mode");
    }

    @PutMapping("/chat-topic")
    public Mono<Result<Object>> updateChatTopic(@RequestBody Map<String,Object> body) {
        return forwardPanel(HttpMethod.PUT, null, body, "/chat-topic");
    }

    @PostMapping("/panel")
    public Mono<Result<Object>> controlPanel(@RequestBody Map<String,Object> body) {
        return forwardPanel(HttpMethod.POST, null, body);
    }
    @GetMapping("/tuning")
    public Mono<Result<Object>> tuning(@RequestParam String deviceId,
                                      @RequestParam(defaultValue="0") int after,
                                      @RequestParam(defaultValue="0") int epoch) {
        return forwardPanel(HttpMethod.GET, deviceId, null, "/tuning?after="+after+"&epoch="+epoch);
    }
    @PostMapping("/tuning")
    public Mono<Result<Object>> tune(@RequestBody Map<String,Object> body) {
        return forwardPanel(HttpMethod.POST, null, body, "/tuning");
    }
    @PostMapping("/calibration")
    public Mono<Result<Object>> calibration(@RequestBody Map<String,Object> body) {
        return forwardPanel(HttpMethod.POST, null, body, "/calibration");
    }
    private Mono<Result<Object>> forwardPanel(HttpMethod method,String device,Map<String,Object> body) {
        return forwardPanel(method, device, body, "/panel");
    }
    private Mono<Result<Object>> forwardPanel(HttpMethod method,String device,Map<String,Object> body,String path) {
        var uri=org.springframework.web.util.UriComponentsBuilder.fromUriString(pythonBaseUrl+"/xiaozhi/device"+path);
        if(device!=null) uri.queryParam("deviceId",device);
        var request=webClient.method(method).uri(uri.build().encode().toUri())
            .header("Service-Key",panelKey.isBlank()?"xiaozhi-device":panelKey);
        var spec=body==null?request:request.bodyValue(body);
        return spec.exchangeToMono(response->response.bodyToMono(Map.class).map(result->{
            if(response.statusCode().is2xxSuccessful()&&Integer.valueOf(0).equals(result.get("code"))) return Result.<Object>ok(result.get("data"));
            return Result.<Object>error(String.valueOf(result.getOrDefault("msg","设备操作未确认")));
        })).switchIfEmpty(Mono.just(Result.error("设备没有返回状态")))
          .timeout(Duration.ofSeconds(16)).onErrorReturn(Result.error("设备服务不可达或请求超时，执行结果未知，请刷新核实"));
    }

    @GetMapping("/info")
    public Result<DeviceEntity> info() {
        return Result.ok(deviceService.getDeviceInfo());
    }

}
