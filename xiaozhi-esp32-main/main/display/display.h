#ifndef DISPLAY_H
#define DISPLAY_H

#include "emoji_collection.h"

#define HAVE_LVGL 1
#include <lvgl.h>

#include <esp_timer.h>
#include <esp_log.h>
#include <esp_pm.h>

#include <string>
#include <chrono>

enum class PetMode { Standard, Focus, Music, Chat };

class Theme {
public:
    Theme(const std::string& name) : name_(name) {}
    virtual ~Theme() = default;

    inline std::string name() const { return name_; }
private:
    std::string name_;
};

class Display {
public:
    // Display 定义与屏幕控制器无关的 UI 接口，LCD/OLED/无屏板型分别实现。
    Display();
    virtual ~Display();

    virtual void SetStatus(const char* status);
    // 固件升级专用界面；phase 使用 OTA 阶段名，结束阶段为 completed/failed。
    virtual void SetUpgradeProgress(const char* target, const char* phase, int progress) {}
    virtual void ShowNotification(const char* notification, int duration_ms = 3000);
    virtual void ShowNotification(const std::string &notification, int duration_ms = 3000);
    virtual void SetEmotion(const char* emotion);
    virtual void SetPetDisplayState(PetMode mode, int stage) {}
    virtual void SetConnecting(bool connecting) {}
    virtual void SetChatMessage(const char* role, const char* content);
    virtual void BeginAssistantResponse() {}
    virtual void SetMusicTitle(const char* title) {}
    virtual void ClearChatMessages();
    virtual void SetTheme(Theme* theme);
    virtual Theme* GetTheme() { return current_theme_; }
    virtual void UpdateStatusBar(bool update_all = false);
    virtual void SetupUI() { 
        setup_ui_called_ = true;
    }

    inline int width() const { return width_; }
    inline int height() const { return height_; }
    inline bool IsSetupUICalled() const { return setup_ui_called_; }

protected:
    int width_ = 0;
    int height_ = 0;
    bool setup_ui_called_ = false;  // 防止派生类在 LVGL 对象创建前更新界面。

    Theme* current_theme_ = nullptr;

    friend class DisplayLockGuard;
    virtual bool Lock(int timeout_ms = 0) = 0;
    virtual void Unlock() = 0;
};


class DisplayLockGuard {
public:
    // RAII 获取 LVGL/显示锁；退出作用域自动释放，减少漏解锁。
    DisplayLockGuard(Display *display) : display_(display) {
        if (!display_->Lock(30000)) {
            ESP_LOGE("Display", "Failed to lock display");
        }
    }
    ~DisplayLockGuard() {
        display_->Unlock();
    }

private:
    Display *display_;
};

class NoDisplay : public Display {
private:
    virtual bool Lock(int timeout_ms = 0) override {
        return true;
    }
    virtual void Unlock() override {}
};

#endif
