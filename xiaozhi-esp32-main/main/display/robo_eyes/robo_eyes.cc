// Adapted from willrnsantana/robo_eyes_esphome (upstream README declares MIT).
// See UPSTREAM.md for attribution and adaptation details.
// =============================================================================
// robo_eyes.cpp — Animated robot eyes for ESPHome LVGL displays
//
// Drawing via LV_EVENT_DRAW_MAIN on a full-size lv_obj_t.
// No lv_canvas required. Fixes: lv_draw_triangle_dsc_t uses .color/.opa.
// =============================================================================
#include "robo_eyes.h"
#include "sdkconfig.h"
#include <cstring>

namespace robo_eyes {

static const char *const TAG = "robo_eyes";
static constexpr uint32_t kTransitionMs = 450;
static constexpr uint32_t kIdlePoseMinMs = 28000;
static constexpr uint32_t kIdlePoseJitterMs = 8000;
static constexpr uint32_t kIdlePeekMs = kTransitionMs + 4000;
static constexpr uint32_t kIdleSleepMs = 120000;
static constexpr uint32_t kIdleSnoreMs = 60000;

static uint32_t IdlePoseDelay() {
    return kIdlePoseMinMs + esp_random() % (kIdlePoseJitterMs + 1);
}

static float SmoothStep(uint32_t elapsed) {
    const float t = std::min(elapsed, kTransitionMs) / static_cast<float>(kTransitionMs);
    return t * t * (3.0f - 2.0f * t);
}

// =============================================================================
// setup()
// =============================================================================
RoboEyes::RoboEyes(lv_obj_t* parent, int width, int height) {
    disp_w_ = width;
    disp_h_ = height;
    eye_width_ = std::max(12, width * 26 / 100);
    eye_height_ = std::max(8, std::min(height * 40 / 100, width * 23 / 100));
    eye_gap_ = width * 12 / 100;
    border_radius_ = eye_width_ / 3;
    screen_ = lv_obj_get_screen(parent);

    // ── Full-size drawing object with custom draw callback ────────────────────
    // Using lv_obj instead of lv_canvas — works with ESPHome's default LVGL
    // build which does not enable LV_USE_CANVAS.
    draw_obj_ = lv_obj_create(parent);
    lv_obj_set_size(draw_obj_, disp_w_, disp_h_);
    lv_obj_set_pos(draw_obj_, 0, 0);
    lv_obj_set_style_bg_color(draw_obj_, lv_color_hex(bg_color_), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(draw_obj_, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_pad_all(draw_obj_, 0, LV_PART_MAIN);
    lv_obj_set_style_border_width(draw_obj_, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(draw_obj_, 0, LV_PART_MAIN);
    lv_obj_clear_flag(draw_obj_, LV_OBJ_FLAG_SCROLLABLE);

    // Register draw callback — called by LVGL whenever draw_obj_ is invalidated
    lv_obj_add_event_cb(draw_obj_, s_draw_cb, LV_EVENT_DRAW_MAIN, this);

    // ── Seed animation timers ─────────────────────────────────────────────────
    uint32_t now     = millis_();
    next_blink_ms_   = now + blink_interval_ms_;
    next_wander_ms_  = now + wander_interval_ms_;

    // ── LVGL animation timer ──────────────────────────────────────────────────
    uint32_t period = (fps_ > 0) ? (1000u / (uint32_t) fps_) : 40u;
    timer_ = lv_timer_create(s_tick, period, this);

    ESP_LOGI(TAG, "RoboEyes ready — period %u ms", (unsigned) period);
}

// =============================================================================
// Public API
// =============================================================================
RoboEyes::~RoboEyes() {
    // Owner holds the display lock and destroys us before the parent object.
    if (timer_) lv_timer_delete(timer_);
    if (draw_obj_) lv_obj_delete(draw_obj_);
}

const RoboEyes::Expression* RoboEyes::FindExpression(const char* name) {
    if (!name) return nullptr;
    if (!strcmp(name, "relaxed") || !strcmp(name, "speaking")) name = "neutral";
    if (!strcmp(name, "listening_active")) name = "listening";
    if (!strcmp(name, "funny")) name = "laughing";
    if (!strcmp(name, "embarrassed")) name = "shy";
    if (!strcmp(name, "shocked")) name = "surprised";
    if (!strcmp(name, "closed") || !strcmp(name, "sleepy") || !strcmp(name, "tired")) name = "snoring";
    if (!strcmp(name, "silly")) name = "laughing";
    if (!strcmp(name, "cool")) name = "confident";
    if (!strcmp(name, "delicious") || !strcmp(name, "kissy")) name = "loving";
    // Eye height L/R, roundness, arch L, mouth curve/open/width, eye width,
    // arch R, mirrored tilt, vertical offset. All fields use one transition.
    static const Expression expressions[] = {
        {"neutral", Mood::DEFAULT, Effect::NONE, {1,1,.45f,0,.018f,0,.10f,1}},
        {"happy", Mood::DEFAULT, Effect::STARS, {.32f,.32f,.45f,.82f,.07f,.08f,.16f,1.05f,.82f}},
        {"laughing", Mood::HAPPY, Effect::STARS, {.20f,.20f,.45f,.94f,.05f,.67f,.19f,1.05f,.94f}},
        {"loving", Mood::DEFAULT, Effect::HEARTS, {.40f,.40f,.45f,.74f,.06f,.10f,.13f,1,.74f}},
        {"curious", Mood::DEFAULT, Effect::QUESTION, {1.05f,.73f,.45f,0,.02f,.22f,.08f,.93f,0,-.23f}},
        {"confused", Mood::CONFUSED, Effect::QUESTION, {.85f,.48f,.45f,0,-.03f,.12f,.09f,.91f,-.1f,.48f}},
        {"surprised", Mood::DEFAULT, Effect::RAYS, {1.17f,1.17f,.50f,0,0,.84f,.075f,.85f}},
        {"shy", Mood::DEFAULT, Effect::BLUSH, {.60f,.55f,.45f,.40f,.035f,0,.08f,.89f,.25f,-.16f,.035f}},
        {"confident", Mood::DEFAULT, Effect::RAYS, {.65f,.55f,.43f,.38f,.048f,.05f,.14f,1,.20f,-.25f}},
        {"winking", Mood::DEFAULT, Effect::STARS, {.15f,.95f,.45f,.88f,.055f,.08f,.14f,1}},
        {"peek_left", Mood::DEFAULT, Effect::NONE, {1,1,.45f,0,.018f,0,.10f,1}, -1},
        {"peek_right", Mood::DEFAULT, Effect::NONE, {1,1,.45f,0,.018f,0,.10f,1}, 1},
        {"daydream", Mood::DEFAULT, Effect::DAYDREAM, {.65f,.65f,.45f,0,0,0,.065f,.91f}, 2},
        {"snoring", Mood::DEFAULT, Effect::SLEEP, {.14f,.14f,.48f,-.34f,.01f,.40f,.065f,1,-.34f,0,.07f}},
        {"yawn", Mood::DEFAULT, Effect::NONE, {.13f,.13f,.45f,.50f,0,1,.095f,1,.50f,0,.04f}},
        {"sad", Mood::TIRED, Effect::NONE, {.72f,.72f,.44f,-.10f,-.03f,.06f,.095f,.91f,-.10f,-.67f}},
        {"crying", Mood::TIRED, Effect::TEARS, {.24f,.24f,.45f,-.35f,-.05f,.42f,.12f,1,-.35f,.44f}},
        {"angry", Mood::ANGRY, Effect::ANGRY, {.57f,.57f,.34f,-.17f,-.042f,.05f,.11f,1,-.17f,.82f}},
        {"chuckle", Mood::DEFAULT, Effect::NONE, {.45f,.45f,.45f,.65f,.045f,.22f,.14f,1,.65f}},
        {"listening", Mood::DEFAULT, Effect::NONE, {1.05f,1.05f,.45f,0,.02f,.05f,.085f,.98f}},
        {"thinking", Mood::DEFAULT, Effect::QUESTION, {.80f,.92f,.45f,0,0,.06f,.07f,.92f,.08f}},
        {"singing", Mood::HAPPY, Effect::MUSIC, {.29f,.29f,.48f,.8f,.04f,.5f,.15f,1.05f,.8f}},
        {"reminder_call", Mood::DEFAULT, Effect::RAYS, {1.02f,1.02f,.45f,0,.033f,.21f,.14f,.97f}},
        {"reminder_wait", Mood::DEFAULT, Effect::DAYDREAM, {.97f,.97f,.45f,0,.016f,.05f,.075f,1}},
        {"reminder_ack", Mood::HAPPY, Effect::CONFETTI, {.30f,.30f,.45f,.84f,.06f,.24f,.16f,1.05f,.84f}},
    };
    for (const auto& expression : expressions) if (!strcmp(name, expression.name)) return &expression;
    return nullptr;
}

bool RoboEyes::IsExpression(const char* name) { return FindExpression(name) != nullptr; }

bool RoboEyes::ApplyExpression(const char* name) {
    auto expression = FindExpression(name);
    if (!expression) return false;
    if (expression_name_ == expression->name) return true;
    from_pose_ = pose_;
    target_pose_ = expression->pose;
    target_pose_[11] = expression->gaze == 2 ? .045f : 0;
    target_pose_[12] = expression->gaze == 2 ? -.07f : 0;
    target_pose_[13] = expression->gaze == 2 ? 0 : expression->gaze;
    expression_name_ = expression->name;
    transitioning_ = true;
    transition_started_ms_ = millis_();
    set_mood(expression->mood);
    StartEffect(expression->effect, expression->effect == Effect::CONFETTI ? 2800 : 0);
    return true;
}

void RoboEyes::SetRequestedEmotion(const char* emotion) {
    requested_until_ = 0;
    emotion_hold_until_ = 0;
    acknowledgement_until_ = 0;
    SetEmotion(emotion);
    requested_until_ = millis_() + 8000;
}

void RoboEyes::SetEmotion(const char* emotion) {
    const char* e = emotion ? emotion : "neutral";
    if (requested_until_ && static_cast<int32_t>(millis_() - requested_until_) < 0 &&
        strncmp(e, "reminder_", 9) && strcmp(e, "singing")) return;
    requested_until_ = 0;
    const bool activity_reset = !strcmp(e, "neutral") || !strcmp(e, "listening");
    if (activity_reset && emotion_hold_until_ &&
        static_cast<int32_t>(millis_() - emotion_hold_until_) < 0) {
        // Keep the reply's face while still reflecting whether we are listening.
        attentive_ = !strcmp(e, "listening");
        return;
    }
    // Let the confirmation smile finish across the normal stop/standby messages.
    if (acknowledgement_until_ && static_cast<int32_t>(millis_() - acknowledgement_until_) < 0 &&
        (!strcmp(e, "neutral") || !strcmp(e, "listening"))) return;
    acknowledgement_until_ = 0;
    emotion_hold_until_ = 0;
    attentive_ = !strcmp(e, "listening") || !strcmp(e, "listening_active") || !strcmp(e, "reminder_wait");
    thinking_ = !strcmp(e, "thinking");
    reminder_wait_ = !strcmp(e, "reminder_wait");
    if (!ApplyExpression(e)) ApplyExpression("neutral");
    const bool reminder = strncmp(expression_name_, "reminder_", 9) == 0;
    dialogue_emotion_ = !attentive_ && !thinking_ && !reminder &&
        strcmp(expression_name_, "neutral") && strcmp(expression_name_, "singing");
    if (!strcmp(expression_name_, "reminder_ack")) acknowledgement_until_ = millis_() + 2800;
}

void RoboEyes::set_mood(Mood m) {
    if (mood_ == m) return;
    ESP_LOGD(TAG, "mood %d -> %d", (int) mood_, (int) m);
    mood_ = m;
    tpx_  = 0.0f;
    tpy_  = 0.0f;
    // Keep the natural blink schedule instead of blinking at every emotion change.
}

void RoboEyes::SetSpeaking(bool speaking) {
    if (speaking) SetIdle(false);
    if (speaking && !speaking_) speaking_started_ms_ = millis_();
    if (!speaking && speaking_ && dialogue_emotion_ && !reminder_wait_) {
        emotion_hold_until_ = millis_() + 6000;
    }
    if (speaking) emotion_hold_until_ = 0;
    speaking_ = speaking;
    if (speaking && thinking_) ApplyExpression("neutral");
    if (speaking) { attentive_ = false; thinking_ = false; }
}

void RoboEyes::SetIdle(bool idle) {
    if (idle_ == idle) return;
    idle_ = idle;
    if (idle) {
        ResetIdleCycle(millis_());
    } else {
        if (!strcmp(expression_name_, "snoring") ||
            (!dialogue_emotion_ && !requested_until_ && !acknowledgement_until_)) ApplyExpression("neutral");
        requested_until_ = 0;
        emotion_hold_until_ = 0;
    }
}

void RoboEyes::ResetIdleCycle(uint32_t now) {
    idle_started_ms_ = now;
    idle_snore_started_ms_.reset();
    next_idle_ms_ = now + IdlePoseDelay();
}

void RoboEyes::SetBondStage(int stage) {
    if (stage == bond_stage_) return;
    bond_stage_ = std::clamp(stage, 0, 4);
    idle_faces_used_ = 0;
    last_idle_choice_ = 255;
}

// =============================================================================
// LVGL timer callback
// =============================================================================
void RoboEyes::s_tick(lv_timer_t *t) {
    auto *self = static_cast<RoboEyes *>(lv_timer_get_user_data(t));
    if (self) self->tick();
}

// =============================================================================
// LVGL draw callback — called during LVGL render cycle
// =============================================================================
void RoboEyes::s_draw_cb(lv_event_t *e) {
    auto *self  = static_cast<RoboEyes *>(lv_event_get_user_data(e));
    lv_layer_t *layer = lv_event_get_layer(e);
    if (self && layer) self->draw_frame_(layer);
}

// =============================================================================
// tick() — update animation state, then invalidate to trigger draw callback
// =============================================================================
void RoboEyes::tick() {
    if (!draw_obj_ || !screen_) return;
    if (lv_screen_active() != screen_ || !lv_obj_is_visible(draw_obj_)) return;

    uint32_t now = millis_();
    frame_++;
    if (requested_until_ && static_cast<int32_t>(now - requested_until_) >= 0) {
        requested_until_ = 0;
        emotion_hold_until_ = 0;
        SetEmotion("neutral");
    }
    if (emotion_hold_until_ && static_cast<int32_t>(now - emotion_hold_until_) >= 0) {
        emotion_hold_until_ = 0;
        dialogue_emotion_ = false;
        SetEmotion(attentive_ ? "listening" : "neutral");
    }
    if (acknowledgement_until_ && static_cast<int32_t>(now - acknowledgement_until_) >= 0) {
        acknowledgement_until_ = 0;
        SetEmotion(attentive_ ? "listening" : "neutral");
    }

    // The stage only affects the awake standby pool. Long standby always sleeps.
    if (idle_ && !connecting_ && !speaking_ && !attentive_ && !thinking_ && !reminder_wait_ &&
        !emotion_hold_until_ && !requested_until_ && !acknowledgement_until_) {
        if (static_cast<uint32_t>(now - idle_started_ms_) >= kIdleSleepMs) {
            if (!idle_snore_started_ms_ || strcmp(expression_name_, "snoring")) {
                // Start counting once the automatic snore can actually be shown.
                idle_snore_started_ms_ = now;
                ApplyExpression("snoring");
            } else if (static_cast<uint32_t>(now - *idle_snore_started_ms_) >= kIdleSnoreMs) {
                ResetIdleCycle(now);
                ApplyExpression("neutral");
            }
            dialogue_emotion_ = false;
        } else if (!transitioning_ && static_cast<int32_t>(now - next_idle_ms_) >= 0) {
            const char* next = "neutral";
            if (strncmp(expression_name_, "peek_", 5) != 0) {
                static const char* const names[] = {
                    "neutral", "curious", "peek_left", "peek_right", "happy", "daydream", "loving", "winking", "chuckle",
                };
                static constexpr uint8_t counts[] = {4, 5, 6, 7, 9};
                const uint8_t count = counts[bond_stage_];
                const uint16_t all = (1u << count) - 1u;
                if ((idle_faces_used_ & all) == all) idle_faces_used_ = 0;
                uint8_t choice = rng_() % count;
                while ((idle_faces_used_ & (1u << choice)) || choice == last_idle_choice_)
                    choice = (choice + 1u) % count;
                idle_faces_used_ |= 1u << choice;
                last_idle_choice_ = choice;
                next = names[choice];
            }
            const uint32_t dwell = strncmp(next, "peek_", 5) == 0 ? kIdlePeekMs : IdlePoseDelay();
            next_idle_ms_ = now + dwell;
            ApplyExpression(next);
            dialogue_emotion_ = false;
        }
    }
    if (transitioning_) {
        const uint32_t elapsed = now - transition_started_ms_;
        const float eased = SmoothStep(elapsed);
        for (size_t i = 0; i < pose_.size(); ++i) pose_[i] = lerp_(from_pose_[i], target_pose_[i], eased);
        transitioning_ = elapsed < kTransitionMs;
    }

#ifdef CONFIG_USE_ROBO_MOUTH
    // A gentle speaking-state animation, not phoneme or audio-amplitude tracking.
    const float elapsed = static_cast<uint32_t>(now - speaking_started_ms_) / 1000.0f;
    const float syllable = 0.5f + 0.5f * sinf(elapsed * 17.0f);
    const float envelope = 0.65f + 0.35f * sinf(elapsed * 5.0f);
    const float target = speaking_ && !reminder_wait_
        ? (accent_.kind == Effect::MUSIC ? .3f + .35f * (.5f + .5f * sinf(elapsed * 4.2f)) : syllable * envelope)
        : (accent_.kind == Effect::SLEEP ? .18f + .18f * sinf((now - accent_.started) * .0026f)
                                       : 0.0f);
    mouth_open_ = lerp_(mouth_open_, target, speaking_ ? 0.45f : 0.35f);
#endif

    // ── Blink state machine ───────────────────────────────────────────────────
    if (mood_ == Mood::ANGRY || accent_.kind == Effect::SLEEP) {
        openness_    = lerp_(openness_, 1.0f, 0.12f);
        blink_phase_ = 0;
        next_blink_ms_ = now + blink_interval_ms_;
    } else if (blink_phase_ == 0) {
        openness_ = lerp_(openness_, 1.0f, 0.14f);
        if (static_cast<int32_t>(now - next_blink_ms_) >= 0) {
            blink_phase_ = 1;
            uint32_t var = blink_variation_ms_ > 0 ? rng_() % blink_variation_ms_ : 0u;
            next_blink_ms_ = now + blink_interval_ms_ + var;
        }
    } else if (blink_phase_ == 1) {
        openness_ -= 0.22f;
        if (openness_ <= 0.01f) { openness_ = 0.0f; blink_phase_ = 2; }
    } else {
        openness_ += 0.16f;
        if (openness_ >= 0.98f) { openness_ = 1.0f; blink_phase_ = 0; }
    }

    // ── Pupil wander ──────────────────────────────────────────────────────────
    float wander_speed = 0.03f;
    switch (mood_) {
        case Mood::CURIOUS:
            wander_speed = 0.04f;
            if (static_cast<int32_t>(now - next_wander_ms_) >= 0) {
                tpx_ = (float)((int)(rng_() % 200) - 100) / 100.0f * 0.75f;
                tpy_ = (float)((int)(rng_() % 200) - 100) / 100.0f * 0.50f;
                next_wander_ms_ = now + 1800u + rng_() % 1200u;
            }
            break;
        case Mood::TIRED:
            tpx_ = lerp_(tpx_, -0.55f, 0.025f);
            tpy_ = lerp_(tpy_, -0.45f, 0.025f);
            break;
        case Mood::HAPPY:
            tpx_ = sinf((float) frame_ * 0.07f) * 0.35f;
            tpy_ = 0.0f;
            break;
        case Mood::CONFUSED:
            wander_speed = 0.12f;
            if (static_cast<int32_t>(now - next_wander_ms_) >= 0) {
                tpx_ = (float)((int)(rng_() % 200) - 100) / 100.0f * 0.60f;
                tpy_ = (float)((int)(rng_() % 200) - 100) / 100.0f * 0.30f;
                next_wander_ms_ = now + 1200u + rng_() % 800u;
            }
            break;
        default:
            if (static_cast<int32_t>(now - next_wander_ms_) >= 0) {
                tpx_ = (float)((int)(rng_() % 200) - 100) / 100.0f * 0.45f;
                tpy_ = (float)((int)(rng_() % 200) - 100) / 100.0f * 0.28f;
                next_wander_ms_ = now + wander_interval_ms_ + rng_() % 2000u;
            }
            break;
    }
    if (accent_.kind == Effect::SLEEP) tpx_ = tpy_ = 0;
    if (attentive_) { tpx_ = 0.0f; tpy_ = 0.0f; }
    if (thinking_) { tpx_ = sinf(frame_ * 0.025f) * 0.4f; tpy_ = -0.25f; }
    px_ = lerp_(px_, tpx_, wander_speed);
    py_ = lerp_(py_, tpy_, wander_speed);

    // ── Bounce (HAPPY) ────────────────────────────────────────────────────────
    bounce_y_ = (mood_ == Mood::HAPPY)
                ? sinf((float) frame_ * 0.08f) * 1.5f
                : lerp_(bounce_y_, 0.0f, 0.1f);

    // ── Flicker (ANGRY / CONFUSED) ────────────────────────────────────────────
    const float flicker = mood_ == Mood::ANGRY || mood_ == Mood::CONFUSED ? sinf(frame_ * .08f) * 1.2f : 0;
    flicker_x_ = lerp_(flicker_x_, flicker, .12f);

    // Request redraw; style is constant and must not be changed from draw callbacks.
    lv_obj_invalidate(draw_obj_);
}

// =============================================================================
// draw_frame_() — called from s_draw_cb during LVGL render
// =============================================================================
void RoboEyes::draw_frame_(lv_layer_t *layer) {
    // LVGL draw coordinates are absolute, including our subtitle-safe parent offset.
    lv_area_t bounds;
    lv_obj_get_coords(draw_obj_, &bounds);
    const float outline_motion = show_pupils_ ? 0.0f : 1.0f - .80f * fabsf(pose_[13]);
    const float gaze_x = px_ * 7.0f * outline_motion;
    const float gaze_y = py_ * 5.0f * outline_motion;
    const float cx = bounds.x1 + disp_w_ * (0.5f + pose_[11]) + gaze_x;
    const float cy = bounds.y1 + disp_h_ *
#ifdef CONFIG_USE_ROBO_MOUTH
        (0.40f + pose_[10] + pose_[12])
#else
        (0.50f + pose_[10] + pose_[12])
#endif
        + bounce_y_ + gaze_y;
    const float vis_h = (float) eye_height_ * clamp_(openness_, 0.0f, 1.0f);

    if (cyclops_) {
        draw_eye_(layer, cx + flicker_x_, cy, (float) eye_width_, vis_h, true);
    } else {
        const float total_w = (float)(eye_width_ * 2 + eye_gap_ + space_between_);
        const float lx = cx - total_w * 0.5f + (float) eye_width_ * 0.5f + flicker_x_;
        const float rx = cx + total_w * 0.5f - (float) eye_width_ * 0.5f + flicker_x_;
        draw_eye_(layer, lx, cy, (float) eye_width_, vis_h, true);
        draw_eye_(layer, rx, cy, (float) eye_width_, vis_h, false);
    }
#ifdef CONFIG_USE_ROBO_MOUTH
    draw_mouth_(layer, bounds.x1 + disp_w_ * (0.5f + pose_[11] * .18f) + gaze_x * .35f,
                bounds.y1 + disp_h_ * (.76f + pose_[10] * .30f) + bounce_y_ * .3f);
#endif
    draw_effects_(layer, bounds);
}

void RoboEyes::StartEffect(Effect effect, uint32_t duration) {
    if (accent_.kind == effect && duration == 0) return;
    previous_accent_ = accent_;
    accent_changed_ms_ = millis_();
    accent_ = {effect, accent_changed_ms_, duration};
}

void RoboEyes::draw_effects_(lv_layer_t* layer, const lv_area_t& bounds) {
    if (connecting_) {
        draw_accent_(layer, bounds, accent_, 1);
        return;
    }
    const float blend = SmoothStep(millis_() - accent_changed_ms_);
    if (blend < 1) draw_accent_(layer, bounds, previous_accent_, 1 - blend);
    draw_accent_(layer, bounds, accent_, blend);
}

void RoboEyes::draw_accent_(lv_layer_t* layer, const lv_area_t& bounds, const Accent& accent, float opacity) {
    if (!connecting_ && (accent.kind == Effect::NONE || opacity < .01f)) return;
    constexpr float pi = 3.14159265f;
    const float elapsed = static_cast<uint32_t>(millis_() - accent.started) / 1000.0f;
    const float scale = std::min(disp_w_, disp_h_) / 160.0f;
    const float cx = bounds.x1 + disp_w_ * .5f;
    const float cy = bounds.y1 + disp_h_ * .40f;
    auto dot = [&](float x, float y, float radius, uint32_t color, float opacity) {
        lv_draw_rect_dsc_t d;
        lv_draw_rect_dsc_init(&d);
        d.bg_color = lv_color_hex(color);
        d.bg_opa = static_cast<lv_opa_t>(clamp_(opacity, 0, 1) * 255);
        d.radius = LV_RADIUS_CIRCLE;
        lv_area_t area = {static_cast<int32_t>(x-radius), static_cast<int32_t>(y-radius),
                          static_cast<int32_t>(x+radius), static_cast<int32_t>(y+radius)};
        // Particles remain inside the face object, away from status and subtitles.
        area.x1 = std::max(area.x1, bounds.x1);
        area.y1 = std::max(area.y1, bounds.y1);
        area.x2 = std::min(area.x2, bounds.x2);
        area.y2 = std::min(area.y2, bounds.y2);
        if (area.x1 <= area.x2 && area.y1 <= area.y2) lv_draw_rect(layer, &d, &area);
    };
    auto line = [&](float x1, float y1, float x2, float y2, uint32_t color, float opacity) {
        lv_draw_line_dsc_t d;
        lv_draw_line_dsc_init(&d);
        d.p1 = {static_cast<lv_value_precise_t>(x1), static_cast<lv_value_precise_t>(y1)};
        d.p2 = {static_cast<lv_value_precise_t>(x2), static_cast<lv_value_precise_t>(y2)};
        d.color = lv_color_hex(color);
        d.opa = static_cast<lv_opa_t>(clamp_(opacity, 0, 1) * 255);
        d.width = std::max(1, static_cast<int>(scale * 1.7f));
        d.round_start = d.round_end = true;
        lv_draw_line(layer, &d);
    };
    if (connecting_) {
        const float phase = millis_() / 180.0f;
        for (int i=0; i<8; ++i) {
            const float a = i*pi/4;
            const float brightness = .2f + .8f * (.5f+.5f*cosf(a-phase));
            dot(cx+cosf(a)*9*scale, bounds.y1+15*scale+sinf(a)*9*scale,
                1.8f*scale, eye_color_, brightness);
        }
        return;
    }
    const float remaining = 1.0f - clamp_(elapsed * 1000 / std::max<uint32_t>(1,accent.duration),0,1);
    const float fade = opacity * (accent.duration == 0 ? 1.0f : std::min(1.0f, remaining * 4));
    if (fade < .01f) return;
    if (accent.kind == Effect::MUSIC) {
        // Draw notes geometrically: independent of the selected font's glyphs.
        for (int i = 0; i < 4; ++i) {
            const float t = fmodf(elapsed * .30f + i * .25f, 1.0f);
            const float x = cx + (i % 2 ? -1 : 1) * disp_w_ * .34f + sinf(t * 5 + i) * 3 * scale;
            const float y = cy + 18 * scale - t * disp_h_ * .36f;
            const float opacity = sinf(t * pi) * .85f * fade;
            const uint32_t color = i % 2 ? 0xffcf70 : 0x92ddff;
            dot(x, y, 2.5f * scale, color, opacity);
            line(x + 2 * scale, y, x + 2 * scale, y - 11 * scale, color, opacity);
            line(x + 2 * scale, y - 11 * scale, x + 7 * scale, y - 8 * scale, color, opacity);
        }
    } else if (accent.kind == Effect::TEARS) {
        for (int side : {-1, 1}) for (int i = 0; i < 2; ++i) {
            const float t = fmodf(elapsed * .55f + i * .5f, 1.0f);
            const float x = cx + side * disp_w_ * .30f;
            const float y = cy + eye_height_ * .45f + t * disp_h_ * .22f;
            dot(x, y, (1.5f + t) * scale, 0x80cfff, (1-t)*fade);
            line(x, y-4*scale, x, y, 0x80cfff, (1-t)*fade);
        }
    } else if (accent.kind == Effect::BLUSH) {
        for (int side : {-1,1}) {
            const float x = cx+side*disp_w_*.36f;
            for (int i=-1; i<=1; ++i)
                line(x+i*5*scale,cy+eye_height_*.62f,x+(i*5+2)*scale,
                     cy+eye_height_*.62f+5*scale,0xff819a,.65f*fade);
        }
    } else if (accent.kind == Effect::HEARTS) {
        for (int side : {-1,1}) {
            const float x = cx + side * disp_w_ * .34f;
            const float y = cy + (10 + 2 * sinf(elapsed * 2)) * scale;
            const float r = 2.7f * scale;
            const uint32_t color = 0xff9bad;
            dot(x - r, y, r, color, fade);
            dot(x + r, y, r, color, fade);
            line(x - 1.7f*r, y, x, y + 2.1f*r, color, fade);
            line(x + 1.7f*r, y, x, y + 2.1f*r, color, fade);
        }
    } else if (accent.kind == Effect::SLEEP) {
        const float lift = 3 * scale * sinf(elapsed * 1.2f);
        for (int i = 0; i < 3; ++i) {
            const float size = (4 + 2 * i) * scale;
            const float x = cx + disp_w_ * (.25f + i * .057f);
            const float y = cy - disp_h_ * (.09f + i * .077f) - lift;
            line(x, y, x + size, y, eye_color_, fade);
            line(x + size, y, x, y + size, eye_color_, fade);
            line(x, y + size, x + size, y + size, eye_color_, fade);
        }
    } else if (accent.kind == Effect::STARS) {
        for (int i=0; i<4; ++i) {
            const float a=i*pi/2+pi/4;
            const float x=cx+cosf(a)*disp_w_*.43f;
            const float y=cy+sinf(a)*eye_height_*.8f;
            const float pulse=.5f+.5f*sinf(elapsed*5+i*1.7f);
            const float r=(2+3*pulse)*scale;
            line(x-r,y,x+r,y,0xffdd66,pulse*fade);
            line(x,y-r,x,y+r,0xffdd66,pulse*fade);
        }
    } else if (accent.kind == Effect::DAYDREAM) {
        // Quiet ellipsis, not floating bubbles: a held, absent-minded gaze.
        for (int i=0; i<3; ++i) {
            const float opacity=.35f+.15f*sinf(elapsed*.9f+i*.4f);
            dot(cx+(17+i*6)*scale,cy-eye_height_*.6f,1.2f*scale,0xb9bdff,opacity*fade);
        }
    } else if (accent.kind == Effect::QUESTION) {
        const float x=cx+disp_w_*.34f,y=cy-eye_height_*.65f+sinf(elapsed*2)*2*scale;
        // Small hand-drawn question mark avoids any dependency on font glyphs.
        float px=x-4*scale,py=y;
        for (int i=1; i<=12; ++i) {
            const float a=pi-i*pi*1.5f/12;
            const float nx=x+cosf(a)*4*scale,ny=y-sinf(a)*4*scale;
            line(px,py,nx,ny,0xffd782,.8f*fade); px=nx; py=ny;
        }
        line(px,py,x,y+6*scale,0xffd782,.8f*fade);
        dot(x,y+10*scale,1.2f*scale,0xffd782,fade);
    } else if (accent.kind == Effect::RAYS) {
        const float pulse=.4f+.6f*(.5f+.5f*sinf(elapsed*3));
        for (int side : {-1,1}) for (int i=-1; i<=1; ++i) {
            const float x=cx+side*disp_w_*.36f,y=cy+i*9*scale;
            line(x,y,x+side*5*scale,y+i*3*scale,0xffdf84,pulse*fade);
        }
    } else if (accent.kind == Effect::ANGRY) {
        const float x=cx+disp_w_*.22f,y=bounds.y1+9*scale;
        for (int side : {-1,1}) {
            line(x+side*3*scale,y,x+side*3*scale,y+13*scale,0xff6060,fade);
            line(x-6*scale,y+(6+side*3)*scale,x+6*scale,y+(6+side*3)*scale,0xff6060,fade);
        }
    } else if (accent.kind == Effect::CONFETTI) {
        const float t=clamp_(elapsed/2.8f,0,1);
        const uint32_t colors[]={0xff8eab,0xffdb66,0x76e8cc,0x9ba7ff};
        for (int i=0; i<16; ++i) {
            const float a=pi+(i+.5f)*pi/16;
            const float x=cx+cosf(a)*disp_w_*.43f*t;
            const float y=cy+sinf(a)*disp_h_*.7f*t+disp_h_*.7f*t*t;
            dot(x,y,1.5f*scale,colors[i%4],fade);
        }
    }
}

void RoboEyes::draw_mouth_(lv_layer_t* layer, float cx, float cy) {
    const float width = disp_w_ * pose_[6];
    const float stroke = std::max(2.0f, disp_w_ / 95.0f);
    const float curve = disp_h_ * pose_[4];
    const float opening = disp_h_ * (.068f * pose_[5] + .049f * mouth_open_);
    const int steps = std::max(8, static_cast<int>(width / 2));
    lv_draw_rect_dsc_t d;
    lv_draw_rect_dsc_init(&d);
    d.bg_color = lv_color_hex(mouth_color_);
    d.bg_opa = LV_OPA_COVER;
    d.radius = LV_RADIUS_CIRCLE;

    for (int i = 0; i <= steps; ++i) {
        const float t = 2.0f * i / steps - 1.0f;
        const float arc = sqrtf(std::max(0.0f, 1.0f - t * t));
        const float x = cx + t * width * .5f;
        const float y = cy + curve * (1.0f - t * t);
        const lv_area_t column = {
            static_cast<int32_t>(x - stroke / 2),
            static_cast<int32_t>(y - opening * arc - stroke / 2),
            static_cast<int32_t>(x + stroke / 2),
            static_cast<int32_t>(y + opening * arc + stroke / 2),
        };
        lv_draw_rect(layer, &d, &column);
    }
}

void RoboEyes::draw_eye_(lv_layer_t* layer, float cx, float cy, float width, float height, bool is_left) {
    const float openness = clamp_(openness_, 0, 1);
    const float arch = pose_[is_left ? 3 : 8] * openness;
    const float tilt = pose_[9] * (is_left ? 1.0f : -1.0f) * openness;
    const float half_height = std::max(1.0f, height * pose_[is_left ? 0 : 1] / 2);
    const float span = width * pose_[7] / 2;
    const float radius = clamp_(border_radius_ * (pose_[2] / .45f) * pose_[7] * (2 * half_height / eye_height_),
                                1, std::min(span, half_height));
    const int left = static_cast<int>(roundf(cx - span));
    const int right = static_cast<int>(roundf(cx + span)) - 1;
    lv_draw_rect_dsc_t eye;
    lv_draw_rect_dsc_init(&eye);
    eye.bg_color = lv_color_hex(eye_color_);
    eye.bg_opa = LV_OPA_COVER;

    if (fabsf(arch) < .001f && fabsf(tilt) < .001f) {
        eye.radius = static_cast<int32_t>(roundf(radius));
        const lv_area_t area = {left, static_cast<int32_t>(roundf(cy - half_height)),
                                right, static_cast<int32_t>(roundf(cy + half_height)) - 1};
        lv_draw_rect(layer, &eye, &area);
    } else {
        // Bend the rounded rectangle so smiles and closed lids still morph smoothly.
        const float bend_span = std::min(span, disp_w_ * .09f);
        for (int x = left; x <= right; x += 2) {
            const float offset = x + .5f - cx;
            const float t = clamp_(offset / span, -1, 1);
            const float edge = clamp_((fabsf(offset) - span + radius) / radius, 0, 1);
            const float strip_height = std::max(1.0f, half_height - radius + radius * sqrtf(1 - edge * edge));
            const float center = cy - arch * bend_span * .68f * (1 - t * t) + tilt * t * bend_span * .35f;
            const lv_area_t strip = {x, static_cast<int32_t>(roundf(center - strip_height)),
                std::min(x + 1, right), static_cast<int32_t>(roundf(center + strip_height)) - 1};
            lv_draw_rect(layer, &eye, &strip);
        }
    }

    const float glance = pose_[13];
    const float peek_strength = fabsf(glance);
    if ((show_pupils_ || peek_strength > .01f) && pupil_size_ > 0 && half_height > 4 && fabsf(arch) < .2f) {
        const float pupil_x = show_pupils_ ? clamp_(px_, -1, 1) : 0.0f;
        const float pupil_y = show_pupils_ ? clamp_(py_, -1, 1) : 0.0f;
        const float x = cx + (glance * .42f + pupil_x * (1 - peek_strength) * .38f) * span;
        const float y = cy + pupil_y * half_height * .32f;
        const float rx = std::min(static_cast<float>(pupil_size_) * (show_pupils_ ? 1 : .52f), span * .28f);
        const float ry = std::min(static_cast<float>(pupil_size_) * (show_pupils_ ? 1 : .72f), half_height * .45f);
        lv_draw_rect_dsc_t pupil;
        lv_draw_rect_dsc_init(&pupil);
        pupil.bg_color = lv_color_hex(bg_color_);
        pupil.bg_opa = show_pupils_ ? LV_OPA_COVER : static_cast<lv_opa_t>(210 * peek_strength);
        pupil.radius = LV_RADIUS_CIRCLE;
        const lv_area_t area = {static_cast<int32_t>(x - rx), static_cast<int32_t>(y - ry),
                                static_cast<int32_t>(x + rx), static_cast<int32_t>(y + ry)};
        lv_draw_rect(layer, &pupil, &area);
    }
}

}  // namespace robo_eyes

