#include "lcd_display.h"
#include "gif/lvgl_gif.h"
#include "settings.h"
#include "lvgl_theme.h"
#include "assets/lang_config.h"

#include <vector>
#include <algorithm>
#include <font_awesome.h>
#include <esp_log.h>
#include <esp_err.h>
#include <esp_lvgl_port.h>
#include <esp_psram.h>
#include <cstring>
#include <cstdio>
#include <src/misc/cache/lv_cache.h>

#include "board.h"

#define TAG "LcdDisplay"

LV_FONT_DECLARE(BUILTIN_TEXT_FONT);
LV_FONT_DECLARE(BUILTIN_ICON_FONT);
LV_FONT_DECLARE(font_awesome_30_4);


void LcdDisplay::InitializeLcdThemes() {
    auto text_font = std::make_shared<LvglBuiltInFont>(&BUILTIN_TEXT_FONT);
    auto icon_font = std::make_shared<LvglBuiltInFont>(&BUILTIN_ICON_FONT);
    auto large_icon_font = std::make_shared<LvglBuiltInFont>(&font_awesome_30_4);

    // light theme
    auto light_theme = new LvglTheme("light");
    light_theme->set_background_color(lv_color_hex(0xFFFFFF));
    light_theme->set_text_color(lv_color_hex(0x000000));
    light_theme->set_chat_background_color(lv_color_hex(0xE0E0E0));
    light_theme->set_user_bubble_color(lv_color_hex(0x00FF00));
    light_theme->set_assistant_bubble_color(lv_color_hex(0xDDDDDD));
    light_theme->set_system_bubble_color(lv_color_hex(0xFFFFFF));
    light_theme->set_system_text_color(lv_color_hex(0x000000));
    light_theme->set_border_color(lv_color_hex(0x000000));
    light_theme->set_low_battery_color(lv_color_hex(0x000000));
    light_theme->set_text_font(text_font);
    light_theme->set_icon_font(icon_font);
    light_theme->set_large_icon_font(large_icon_font);

    // dark theme
    auto dark_theme = new LvglTheme("dark");
    dark_theme->set_background_color(lv_color_hex(0x000000));
    dark_theme->set_text_color(lv_color_hex(0xFFFFFF));
    dark_theme->set_chat_background_color(lv_color_hex(0x1F1F1F));
    dark_theme->set_user_bubble_color(lv_color_hex(0x00FF00));
    dark_theme->set_assistant_bubble_color(lv_color_hex(0x222222));
    dark_theme->set_system_bubble_color(lv_color_hex(0x000000));
    dark_theme->set_system_text_color(lv_color_hex(0xFFFFFF));
    dark_theme->set_border_color(lv_color_hex(0xFFFFFF));
    dark_theme->set_low_battery_color(lv_color_hex(0xFF0000));
    dark_theme->set_text_font(text_font);
    dark_theme->set_icon_font(icon_font);
    dark_theme->set_large_icon_font(large_icon_font);

    auto& theme_manager = LvglThemeManager::GetInstance();
    theme_manager.RegisterTheme("light", light_theme);
    theme_manager.RegisterTheme("dark", dark_theme);
}


void LcdDisplay::SetStatus(const char* status) {
    if (!status) return;
    DisplayLockGuard lock(this);
    const bool standby = strcmp(status, Lang::Strings::STANDBY) == 0;
    const bool entering_standby = standby && base_status_ != Lang::Strings::STANDBY;
    if (entering_standby) standby_status_started_us_ = esp_timer_get_time();
    LvglDisplay::SetStatus(status);
    if (!robo_eyes_) return;
    robo_eyes_->SetSpeaking(strcmp(status, Lang::Strings::SPEAKING) == 0 || strcmp(status, "播放音乐") == 0 || strcmp(status, "提醒中") == 0);
    robo_eyes_->SetIdle(standby);
    if (!strcmp(status, Lang::Strings::LISTENING)) {
        robo_eyes_->SetEmotion("listening");
    } else if (!strcmp(status, "正在听你说") || !strcmp(status, "正在识别")) {
        robo_eyes_->SetEmotion("listening_active");
    } else if (!strcmp(status, "没听清，请再说一次") || !strcmp(status, "识别超时，请再说一次") ||
               !strcmp(status, "识别失败，请再说一次")) {
        robo_eyes_->SetEmotion("confused");
    } else if (entering_standby) {
        robo_eyes_->SetEmotion("neutral");
    }
}

const char* LcdDisplay::StandbyStatusText() const {
    if (!robo_eyes_) return nullptr;
    if (((esp_timer_get_time() - standby_status_started_us_) / 5000000) % 2) return Lang::Strings::STANDBY;
    switch (pet_mode_) {
        case PetMode::Focus: return "专注模式";
        case PetMode::Music: return "音乐模式";
        case PetMode::Chat: return "闲聊模式";
        default: return "标准模式";
    }
}

void LcdDisplay::SetPetDisplayState(PetMode mode, int stage) {
    DisplayLockGuard lock(this);
    if (pet_mode_ != mode) {
        pet_mode_ = mode;
        standby_status_started_us_ = esp_timer_get_time();
        RefreshStatusText();
    }
    if (robo_eyes_ && stage >= 0) robo_eyes_->SetBondStage(stage);
}

void LcdDisplay::SetConnecting(bool connecting) {
    DisplayLockGuard lock(this);
    if (robo_eyes_) robo_eyes_->SetConnecting(connecting);
}

bool LcdDisplay::SetFaceExpression(const std::string& emotion) {
    if (!robo_eyes::RoboEyes::IsExpression(emotion.c_str()) || !Lock(3000)) return false;
    const bool available = robo_eyes_ != nullptr;
    if (available) robo_eyes_->SetRequestedEmotion(emotion.c_str());
    Unlock();
    return available;
}

std::string LcdDisplay::GetFaceStateJson() {
    if (!Lock(3000)) return "null";
    std::string result = "null";
    if (robo_eyes_) {
        result = "{\"eyeColor\":" + std::to_string(robo_eyes_->EyeColor()) +
                 ",\"mouthColor\":" + std::to_string(robo_eyes_->MouthColor()) +
                 ",\"expression\":\"" + robo_eyes_->ExpressionName() + "\"}";
    }
    Unlock();
    return result;
}

bool LcdDisplay::SetFaceColors(int eye_color, int mouth_color) {
    // -1 leaves that part unchanged; RGB values are bounded at the MCP boundary.
    if (eye_color < -1 || eye_color > 0xFFFFFF || mouth_color < -1 || mouth_color > 0xFFFFFF) return false;
    if (!Lock(3000)) return false;
    const bool available = robo_eyes_ != nullptr;
    if (available && (eye_color >= 0 || mouth_color >= 0)) {
        // Serialize display and persisted updates; commit before reporting success.
        // Only changed keys are written, and omitted colors remain untouched.
        Settings face_settings("face", true);
        if (eye_color >= 0) {
            if (face_settings.GetInt("eye_color", 0x66CCFF) != eye_color)
                face_settings.SetInt("eye_color", eye_color);
            robo_eyes_->set_eye_color(static_cast<uint32_t>(eye_color));
        }
        if (mouth_color >= 0) {
            if (face_settings.GetInt("mouth_color", 0x66CCFF) != mouth_color)
                face_settings.SetInt("mouth_color", mouth_color);
            robo_eyes_->set_mouth_color(static_cast<uint32_t>(mouth_color));
        }
    }
    Unlock();
    return available;
}

void LcdDisplay::SetEmotion(const char* emotion) {
    if (robo_eyes_) {
        DisplayLockGuard lock(this);
        robo_eyes_->SetEmotion(emotion);
        return;
    }
    if (!setup_ui_called_) {
        ESP_LOGW(TAG, "SetEmotion('%s') called before SetupUI() - emotion will not be displayed!", emotion);
    }
    if (emoji_image_ == nullptr) {
        if (setup_ui_called_) {
            ESP_LOGW(TAG, "SetEmotion('%s') failed: emoji_image_ is nullptr (SetupUI() was called but emoji image not created)", emotion);
        }
        return;
    }

    auto emoji_collection = static_cast<LvglTheme*>(current_theme_)->emoji_collection();
    auto image = emoji_collection != nullptr ? emoji_collection->GetEmojiImage(emotion) : nullptr;
    if (image == nullptr) {
        const char* utf8 = font_awesome_get_utf8(emotion);
        if (utf8 != nullptr && emoji_label_ != nullptr) {
            DisplayLockGuard lock(this);
            if (gif_controller_) {
                gif_controller_->Stop();
                gif_controller_.reset();
            }
            lv_label_set_text(emoji_label_, utf8);
            lv_obj_add_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
            lv_obj_remove_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
        }
        return;
    }

    DisplayLockGuard lock(this);
    // Stop any running GIF animation in the same lock scope as setting new image
    // to prevent LVGL from accessing freed image data between operations
    if (gif_controller_) {
        gif_controller_->Stop();
        gif_controller_.reset();
    }
    if (image->IsGif()) {
        // Create new GIF controller
        gif_controller_ = std::make_unique<LvglGif>(image->image_dsc());

        if (gif_controller_->IsLoaded()) {
            // Set up frame update callback
            gif_controller_->SetFrameCallback([this]() {
                lv_image_set_src(emoji_image_, gif_controller_->image_dsc());
            });

            // Set initial frame and start animation
            lv_image_set_src(emoji_image_, gif_controller_->image_dsc());
            gif_controller_->Start();

            // Show GIF, hide others
            lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
            lv_obj_remove_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
        } else {
            ESP_LOGE(TAG, "Failed to load GIF for emotion: %s", emotion);
            gif_controller_.reset();
        }
    } else {
        lv_image_set_src(emoji_image_, image->image_dsc());
        lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
    }

#if CONFIG_USE_WECHAT_MESSAGE_STYLE
    // In WeChat message style, if emotion is neutral, don't display it
    uint32_t child_count = lv_obj_get_child_cnt(content_);
    if (strcmp(emotion, "neutral") == 0 && child_count > 0) {
        // Stop GIF animation if running
        if (gif_controller_) {
            gif_controller_->Stop();
            gif_controller_.reset();
        }

        lv_obj_add_flag(emoji_image_, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(emoji_label_, LV_OBJ_FLAG_HIDDEN);
    }
#endif
}

void LcdDisplay::SetTheme(Theme* theme) {
    DisplayLockGuard lock(this);

    auto lvgl_theme = static_cast<LvglTheme*>(theme);

    // Get the active screen
    lv_obj_t* screen = lv_screen_active();

    // Set font
    auto text_font = lvgl_theme->text_font()->font();
    auto icon_font = lvgl_theme->icon_font()->font();
    auto large_icon_font = lvgl_theme->large_icon_font()->font();

    if (text_font->line_height >= 40) {
        lv_obj_set_style_text_font(mute_label_, large_icon_font, 0);
        lv_obj_set_style_text_font(battery_label_, large_icon_font, 0);
        lv_obj_set_style_text_font(network_label_, large_icon_font, 0);
    } else {
        lv_obj_set_style_text_font(mute_label_, icon_font, 0);
        lv_obj_set_style_text_font(battery_label_, icon_font, 0);
        lv_obj_set_style_text_font(network_label_, icon_font, 0);
    }
    if (battery_percent_label_) lv_obj_set_style_text_font(battery_percent_label_, text_font, 0);

    // Set parent text color
    lv_obj_set_style_text_font(screen, text_font, 0);
    lv_obj_set_style_text_color(screen, lvgl_theme->text_color(), 0);

    // Set background image
    if (lvgl_theme->background_image() != nullptr) {
        lv_obj_set_style_bg_image_src(container_, lvgl_theme->background_image()->image_dsc(), 0);
    } else {
        lv_obj_set_style_bg_image_src(container_, nullptr, 0);
        lv_obj_set_style_bg_color(container_, lvgl_theme->background_color(), 0);
    }

    // Update top bar background color with 50% opacity
    if (top_bar_ != nullptr) {
        lv_obj_set_style_bg_opa(top_bar_, LV_OPA_50, 0);
        lv_obj_set_style_bg_color(top_bar_, lvgl_theme->background_color(), 0);
    }

    // Update status bar elements
    lv_obj_set_style_text_color(network_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_text_color(status_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_text_color(notification_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_text_color(mute_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_text_color(battery_label_, lvgl_theme->text_color(), 0);
    if (battery_percent_label_) lv_obj_set_style_text_color(battery_percent_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_text_color(emoji_label_, lvgl_theme->text_color(), 0);

    // If we have the chat message style, update all message bubbles
#if CONFIG_USE_WECHAT_MESSAGE_STYLE
    // Set content background opacity
    lv_obj_set_style_bg_opa(content_, LV_OPA_TRANSP, 0);

    // Iterate through all children of content (message containers or bubbles)
    uint32_t child_count = lv_obj_get_child_cnt(content_);
    for (uint32_t i = 0; i < child_count; i++) {
        lv_obj_t* obj = lv_obj_get_child(content_, i);
        if (obj == nullptr) continue;

        lv_obj_t* bubble = nullptr;

        // Check if this object is a container or bubble
        // If it's a container (user or system message), get its child as bubble
        // If it's a bubble (assistant message), use it directly
        if (lv_obj_get_child_cnt(obj) > 0) {
            // Might be a container, check if it's a user or system message container
            // User and system message containers are transparent
            lv_opa_t bg_opa = lv_obj_get_style_bg_opa(obj, LV_PART_MAIN);
            if (bg_opa == LV_OPA_TRANSP) {
                // This is a user or system message container
                bubble = lv_obj_get_child(obj, 0);
            } else {
                // This might be an assistant message bubble itself
                bubble = obj;
            }
        } else {
            // No child elements, might be other UI elements, skip
            continue;
        }

        if (bubble == nullptr) continue;

        // Use saved user data to identify bubble type
        void* bubble_type_ptr = lv_obj_get_user_data(bubble);
        if (bubble_type_ptr != nullptr) {
            const char* bubble_type = static_cast<const char*>(bubble_type_ptr);

            // Apply correct color based on bubble type
            if (strcmp(bubble_type, "user") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->user_bubble_color(), 0);
            } else if (strcmp(bubble_type, "assistant") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->assistant_bubble_color(), 0);
            } else if (strcmp(bubble_type, "system") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->system_bubble_color(), 0);
            } else if (strcmp(bubble_type, "image") == 0) {
                lv_obj_set_style_bg_color(bubble, lvgl_theme->system_bubble_color(), 0);
            }

            // Update border color
            lv_obj_set_style_border_color(bubble, lvgl_theme->border_color(), 0);

            // Update text color for the message
            if (lv_obj_get_child_cnt(bubble) > 0) {
                lv_obj_t* text = lv_obj_get_child(bubble, 0);
                if (text != nullptr) {
                    // Set text color based on bubble type
                    if (strcmp(bubble_type, "system") == 0) {
                        lv_obj_set_style_text_color(text, lvgl_theme->system_text_color(), 0);
                    } else {
                        lv_obj_set_style_text_color(text, lvgl_theme->text_color(), 0);
                    }
                }
            }
        } else {
            ESP_LOGW(TAG, "child[%lu] Bubble type is not found", i);
        }
    }
#else
    // Simple UI mode - just update the main chat message
    if (chat_message_label_ != nullptr) {
        lv_obj_set_style_text_color(chat_message_label_, subtitle_is_user_
            ? lv_color_hex(0x59AFFF) : lvgl_theme->text_color(), 0);
    }

    if (emoji_label_ != nullptr) {
        lv_obj_set_style_text_color(emoji_label_, lvgl_theme->text_color(), 0);
    }

    // Update bottom bar background color with 50% opacity
    if (bottom_bar_ != nullptr) {
        lv_obj_set_style_bg_opa(bottom_bar_, LV_OPA_50, 0);
        lv_obj_set_style_bg_color(bottom_bar_, lvgl_theme->background_color(), 0);
    }
#endif

    // Update low battery popup
    if (music_title_label_) lv_obj_set_style_text_color(music_title_label_, lvgl_theme->text_color(), 0);
    lv_obj_set_style_bg_color(low_battery_popup_, lvgl_theme->low_battery_color(), 0);

    ApplyEyesStyle();

    // No errors occurred. Save theme to settings
    Display::SetTheme(lvgl_theme);
    UpdateMusicTitleLayout();
}

void LcdDisplay::SetHideSubtitle(bool hide) {
    DisplayLockGuard lock(this);
    hide_subtitle_ = hide;
    if (music_title_label_) {
        if (hide || !lv_label_get_text(music_title_label_)[0]) lv_obj_add_flag(music_title_label_, LV_OBJ_FLAG_HIDDEN);
        else lv_obj_remove_flag(music_title_label_, LV_OBJ_FLAG_HIDDEN);
    }

    // Immediately update UI visibility based on the setting
    if (bottom_bar_ != nullptr) {
        if (hide && !subtitle_is_user_) {
            lv_obj_add_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
        } else {
            // Only show if there is actual content to display
            const char* text = (chat_message_label_ != nullptr) ? lv_label_get_text(chat_message_label_) : nullptr;
            if (text != nullptr && text[0] != '\0') {
                lv_obj_remove_flag(bottom_bar_, LV_OBJ_FLAG_HIDDEN);
            }
        }
    }
}

// Called while holding the display lock, after UI creation and after theme changes.
void LcdDisplay::ApplyEyesStyle() {
    if (!robo_eyes_) return;
    auto screen = lv_obj_get_screen(emoji_box_);
    lv_obj_set_style_bg_color(screen, lv_color_black(), 0);
    lv_obj_set_style_bg_image_src(container_, nullptr, 0);
    for (auto obj : {container_, top_bar_, bottom_bar_}) {
        if (!obj) continue;
        lv_obj_set_style_bg_color(obj, lv_color_black(), 0);
        lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    }
    for (auto label : {network_label_, status_label_, notification_label_, mute_label_, battery_label_, chat_message_label_, music_title_label_}) {
        if (label) lv_obj_set_style_text_color(label, lv_color_white(), 0);
    }
    if (chat_message_label_ && subtitle_is_user_) {
        lv_obj_set_style_text_color(chat_message_label_, lv_color_hex(0x59AFFF), 0);
    }
    // Keep the subtitle layout and scrolling mode configured by SetupUI().
}

// 独立遮罩不依赖聊天字幕，待命时钟、表情和网络状态更新不会覆盖升级提示。
void LcdDisplay::SetUpgradeProgress(const char* target, const char* phase, int progress) {
    if (!setup_ui_called_ || !display_ || !target || !phase) return;
    DisplayLockGuard lock(this);
    // ESP32 自身正在刷写时优先显示自身状态，避免另一条链路覆盖画面。
    if (upgrade_target_ == "ESP32" && strcmp(target, "ESP32") != 0) return;
    const bool completed = strcmp(phase, "completed") == 0;
    const bool failed = strcmp(phase, "failed") == 0;
    if ((completed || failed) && upgrade_target_ != target) return;
    if (upgrade_finish_timer_) {
        lv_timer_delete(upgrade_finish_timer_);
        upgrade_finish_timer_ = nullptr;
    }
    upgrade_target_ = target;
    if (!upgrade_panel_) {
        upgrade_panel_ = lv_obj_create(lv_display_get_screen_active(display_));
        lv_obj_remove_style_all(upgrade_panel_);
        lv_obj_set_size(upgrade_panel_, width_, height_);
        lv_obj_center(upgrade_panel_);
        lv_obj_set_style_bg_color(upgrade_panel_, lv_color_hex(0x101820), 0);
        lv_obj_set_style_bg_opa(upgrade_panel_, LV_OPA_COVER, 0);
        lv_obj_set_style_text_color(upgrade_panel_, lv_color_hex(0xFFFFFF), 0);
        auto theme = static_cast<LvglTheme*>(current_theme_);
        lv_obj_set_style_text_font(upgrade_panel_, theme->text_font()->font(), 0);
        lv_obj_remove_flag(upgrade_panel_, LV_OBJ_FLAG_SCROLLABLE);
        auto label = [this](int y) {
            auto obj = lv_label_create(upgrade_panel_);
            lv_obj_set_width(obj, width_ - 24);
            lv_obj_set_style_text_align(obj, LV_TEXT_ALIGN_CENTER, 0);
            lv_obj_align(obj, LV_ALIGN_TOP_MID, 0, y);
            return obj;
        };
        upgrade_title_ = label(height_ / 5);
        upgrade_detail_ = label(height_ * 2 / 5);
        upgrade_progress_ = lv_bar_create(upgrade_panel_);
        lv_obj_set_size(upgrade_progress_, width_ - 48, 10);
        lv_obj_align(upgrade_progress_, LV_ALIGN_TOP_MID, 0, height_ * 3 / 5);
        lv_bar_set_range(upgrade_progress_, 0, 100);
        lv_obj_set_style_bg_color(upgrade_progress_, lv_color_hex(0x253342), LV_PART_MAIN);
        lv_obj_set_style_bg_color(upgrade_progress_, lv_color_hex(0x5CAEFF), LV_PART_INDICATOR);
        upgrade_hint_ = label(height_ * 4 / 5);
    }
    lv_obj_remove_flag(upgrade_panel_, LV_OBJ_FLAG_HIDDEN);
    lv_obj_move_foreground(upgrade_panel_);
    std::string title = upgrade_target_ + (completed ? " 升级完成" : failed ? " 升级未完成" : " 升级中");
    lv_label_set_text(upgrade_title_, title.c_str());
    const char* stage = "准备升级";
    if (strcmp(phase, "downloading") == 0) stage = "下载固件";
    else if (strcmp(phase, "preparing") == 0) stage = "准备底盘";
    else if (strcmp(phase, "bootloader") == 0) stage = "进入升级程序";
    else if (strcmp(phase, "recovering") == 0) stage = "恢复安装";
    else if (strcmp(phase, "transferring") == 0) stage = "传输固件";
    else if (strcmp(phase, "installing") == 0) stage = "安装固件";
    else if (strcmp(phase, "verifying") == 0) stage = "确认设备启动";
    char detail[96];
    snprintf(detail, sizeof(detail), "%s  %d%%", stage, std::max(0, std::min(100, progress)));
    lv_label_set_text(upgrade_detail_, completed ? "固件已更新" :
        failed ? "请在网页查看结果" : detail);
    lv_bar_set_value(upgrade_progress_, std::max(0, std::min(100, progress)), LV_ANIM_OFF);
    lv_label_set_text(upgrade_hint_, completed || failed ? "" : "请勿断电");
    if (completed || failed) {
        // LVGL 定时器与对象共用显示锁；新升级会取消旧定时器，避免误隐藏。
        upgrade_finish_timer_ = lv_timer_create([](lv_timer_t* timer) {
            auto self = static_cast<LcdDisplay*>(lv_timer_get_user_data(timer));
            lv_obj_add_flag(self->upgrade_panel_, LV_OBJ_FLAG_HIDDEN);
            self->upgrade_target_.clear();
            self->upgrade_finish_timer_ = nullptr;
            lv_timer_delete(timer);
        }, 3000, this);
    }
}
