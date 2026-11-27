package com.xiaozhi.modules.user.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.xiaozhi.modules.user.dao.BotConfigDao;
import com.xiaozhi.modules.user.dao.UserDao;
import com.xiaozhi.modules.user.entity.BotConfigEntity;
import com.xiaozhi.modules.user.entity.UserEntity;
import com.xiaozhi.modules.user.service.UserService;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.mockito.Mockito.*;

class PetPersonalityConfigTest {
    @Test void returnsPresetVoicesAndOmitsTheLegacyOverride() throws Exception {
        var controller = new UserController();
        var configs = mock(BotConfigDao.class);
        ReflectionTestUtils.setField(controller, "botConfigDao", configs);
        ReflectionTestUtils.setField(controller, "userDao", mock(UserDao.class));
        var user = new UserEntity();
        user.setId(1L);
        var voice = new BotConfigEntity();
        voice.setConfigKey("voice");
        voice.setConfigValue("zh-CN-YunxiNeural");
        when(configs.selectList(any())).thenReturn(List.of(voice));

        var settings = controller.getConfig(user).getData();
        var catalog = new ObjectMapper().readTree(settings.get("personalities"));
        var defaults = new HashMap<String, String>();
        for (var personality : catalog) {
            defaults.put(personality.path("id").asText(), personality.path("defaultVoice").asText());
        }
        assertEquals(Map.of("lively", "zh-CN-XiaoxiaoNeural", "calm", "zh-CN-XiaoyiNeural",
                "witty", "zh-CN-YunxiaNeural"), defaults);
        assertFalse(settings.containsKey("voice"));
    }

    @Test void setupSavesTheSelectedStyleWithoutRequiringAVoice() throws Exception {
        var controller = new UserController();
        var configs = mock(BotConfigDao.class);
        var userService = mock(UserService.class);
        ReflectionTestUtils.setField(controller, "botConfigDao", configs);
        ReflectionTestUtils.setField(controller, "userDao", mock(UserDao.class));
        ReflectionTestUtils.setField(controller, "userService", userService);
        var user = new UserEntity();
        user.setId(1L);
        var saved = new BotConfigEntity();
        saved.setConfigKey("roles");
        saved.setConfigValue("[{\"id\":\"default\",\"voice\":\"zh-CN-YunxiNeural\"}]");
        when(configs.selectList(any())).thenReturn(List.of(saved));

        TransactionSynchronizationManager.initSynchronization();
        try {
            var result = controller.saveConfig(user, Map.of("name", "小兰", "userName", "小林",
                    "style", "calm", "finishPetSetup", "true"));
            assertEquals(0, result.getCode());
        } finally {
            TransactionSynchronizationManager.clearSynchronization();
        }
        var persisted = ArgumentCaptor.forClass(BotConfigEntity.class);
        verify(configs).updateById(persisted.capture());
        var role = new ObjectMapper().readTree(persisted.getValue().getConfigValue()).get(0);
        assertEquals("calm", role.path("style").asText());
        assertFalse(role.has("voice"));
        verify(userService).updateUser(argThat(updated -> Boolean.FALSE.equals(updated.getPetSetupPending())));
    }

    @Test void resolvesTheCurrentAndLegacyNamesToTheSameProfile() {
        for (String name : new String[]{"witty", "机灵毒舌", "傲娇毒舌"}) {
            assertEquals("witty", ReflectionTestUtils.invokeMethod(UserController.class, "styleId", name));
        }
    }

    @Test void rejectsUnknownStyleDuringSetupAndLaterEdits() {
        var controller = new UserController();
        var configs = mock(BotConfigDao.class);
        ReflectionTestUtils.setField(controller, "botConfigDao", configs);
        ReflectionTestUtils.setField(controller, "userDao", mock(UserDao.class));
        var user = new UserEntity();
        user.setId(1L);
        for (String setup : new String[]{"true", "false"}) {
            var result = controller.saveConfig(user, Map.of("name", "小兰", "userName", "小林",
                    "style", "missing-profile", "finishPetSetup", setup));
            assertNotEquals(0, result.getCode());
        }
        verify(configs, never()).insert(any());
    }

    @Test void rejectsNullRolesWithoutSaving() {
        var controller = new UserController();
        var configs = mock(BotConfigDao.class);
        ReflectionTestUtils.setField(controller, "botConfigDao", configs);
        ReflectionTestUtils.setField(controller, "userDao", mock(UserDao.class));
        var user = new UserEntity();
        user.setId(1L);

        var result = controller.saveConfig(user, Collections.singletonMap("roles", null));

        assertNotEquals(0, result.getCode());
        verify(configs, never()).insert(any());
    }
}
