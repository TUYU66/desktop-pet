"""Execute the production App entry sequence against fake posture/audio ports."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class BluetoothEntryTests(unittest.TestCase):
    def test_live_movement_reports_while_active_and_flushes_after_exit(self):
        compiler = os.environ.get('CXX') or shutil.which('g++')
        if not compiler:
            self.skipTest('Host C++ compiler required')
        source = (ROOT / 'main/protocols/websocket_protocol.cc').read_text(encoding='utf-8')
        start = source.index('void WebsocketProtocol::ReportBluetoothMovement()')
        method = source[start:source.index('\n}\n', start) + 2]
        harness = r'''
#include <atomic>
#include <cassert>
#include <string>
#include <vector>
struct Board {
    int mode=-1;
    std::string sample;
    static Board& GetInstance(){ static Board board; return board; }
    int GetBluetoothControlState() const { return mode; }
    std::string GetBluetoothMovementJson() const { return sample; }
};
struct WebsocketProtocol {
    bool opened=true, send_ok=true;
    std::atomic<bool> bluetooth_movement_live_supported_{false};
    std::atomic<unsigned> ready_generation_{1};
    unsigned bluetooth_movement_generation_=0, bluetooth_movement_final_reports_=0;
    std::vector<std::string> sent;
    bool IsAudioChannelOpened() const { return opened; }
    bool SendText(const std::string& packet) {
        if (!send_ok) return false;
        sent.push_back(packet);
        return true;
    }
    void ReportBluetoothMovement();
};
METHOD
int main() {
    WebsocketProtocol ws;
    auto& board=Board::GetInstance();
    board.mode=1;
    ws.ReportBluetoothMovement();
    assert(ws.sent.empty()); // Old server.
    ws.bluetooth_movement_live_supported_=true;
    ws.ReportBluetoothMovement();
    assert(ws.sent.back().find("\"bluetoothMovement\":null")!=std::string::npos);
    board.sample=R"({"uptimeMs":5000,"movementMs":1990})";
    ws.ReportBluetoothMovement();
    assert(ws.sent.back().find("\"active\":true")!=std::string::npos);
    board.mode=0;
    ws.send_ok=false;
    ws.ReportBluetoothMovement(); // Retry a failed final send on a later tick.
    ws.send_ok=true;
    ws.ReportBluetoothMovement();
    assert(ws.sent.back().find("\"active\":false")!=std::string::npos);
    board.sample=R"({"uptimeMs":5500,"movementMs":2000})";
    ws.ReportBluetoothMovement();
    assert(ws.sent.back().find("\"movementMs\":2000")!=std::string::npos);
    ws.ReportBluetoothMovement();
    assert(ws.sent.size()==4); // No unsolicited reports while idle.
    board.mode=1;
    ws.ReportBluetoothMovement();
    board.mode=0;
    ++ws.ready_generation_;
    ws.ReportBluetoothMovement();
    assert(ws.sent.size()==5); // Never finish an old connection's report on a new one.
}
'''.replace('METHOD', method)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            cpp, binary = path / 'movement.cpp', path / 'movement.exe'
            cpp.write_text(harness, encoding='utf-8')
            subprocess.run([compiler, '-std=c++14', str(cpp), '-o', str(binary)],
                           check=True, capture_output=True, timeout=40)
            subprocess.run([str(binary)], check=True, capture_output=True, timeout=5)

    def test_duplicate_app_requests_replay_terminal_result_without_rerunning_motion(self):
        compiler = os.environ.get('CXX') or shutil.which('g++')
        if not compiler:
            self.skipTest('Host C++ compiler required')
        board = ROOT / 'main/boards/bread-compact-wifi-lcd'
        source = (board / 'stm32_link_receive.cc').read_text(encoding='utf-8')
        start = source.index('    int64_t app_fields[2]{};')
        branch = source[start:source.index('    unsigned int unknown_sequence', start)]
        source = (board / 'stm32_link_protocol.cc').read_text(encoding='utf-8')
        start = source.index('bool ParseFields(')
        parser = source[start:source.index('\n}\n', start) + 2]
        harness = r'''
#include <atomic>
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <cstdlib>
PARSER
struct AppBluetoothRequest { unsigned id; bool enabled; };
unsigned forwarded=0, replies=0, last_id=0;
bool last_success=false;
void xQueueOverwrite(int, const AppBluetoothRequest*) { ++forwarded; }
void CancelBluetoothAnnouncement() {}
struct Stm32Link {
    std::atomic<unsigned> app_bluetooth_id_{0}, app_bluetooth_pending_id_{0}, app_bluetooth_result_{0};
    std::atomic<bool> app_bluetooth_target_{false}, ota_running_{false};
    int app_bluetooth_queue_=1;
    void MarkFrame() {}
    void WriteAppBluetoothResult(unsigned id, bool success) { ++replies; last_id=id; last_success=success; }
    void ProcessLine(const char* line) {
BRANCH
    }
};
int main() {
    Stm32Link link;
    link.ProcessLine("APP_REQ,1,1");
    link.ProcessLine("APP_REQ,1,1");
    assert(forwarded==1 && replies==0);
    link.app_bluetooth_result_=3; // Request 1 completed successfully.
    link.ProcessLine("APP_REQ,1,1");
    link.ProcessLine("APP_REQ,1,0");
    assert(forwarded==1 && replies==1 && last_id==1 && last_success);
    link.ProcessLine("APP_REQ,2,0");
    assert(forwarded==2 && link.app_bluetooth_result_==0);
    link.app_bluetooth_result_=4; // Request 2 completed unsuccessfully.
    link.ProcessLine("APP_REQ,2,0");
    assert(forwarded==2 && replies==2 && last_id==2 && !last_success);
}
'''.replace('PARSER', parser).replace('BRANCH', branch)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            cpp, binary = path / 'retry.cpp', path / 'retry.exe'
            cpp.write_text(harness, encoding='utf-8')
            subprocess.run([compiler, '-std=c++14', str(cpp), '-o', str(binary)],
                           check=True, capture_output=True, timeout=40)
            subprocess.run([str(binary)], check=True, capture_output=True, timeout=5)

    def test_stance_then_prompt_then_completion_and_failure_fences(self):
        compiler = os.environ.get('CXX') or shutil.which('g++')
        if not compiler:
            self.skipTest('Host C++ compiler required')
        source = (ROOT / 'main/boards/bread-compact-wifi-lcd/stm32_link.cc').read_text(encoding='utf-8')
        start = source.index('void Stm32Link::RunAppBluetooth(')
        end = source.index('\n}\n', start) + 2
        method = source[start:end]
        harness = r'''
#include <atomic>
#include <cassert>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>
#define ESP_LOGW(...) ((void)0)
using TickType_t = int;
int clock_tick;
std::function<void()> on_delay;
int xTaskGetTickCount() { return clock_tick++; }
int pdMS_TO_TICKS(int value) { return value; }
void vTaskDelay(int value) { clock_tick += value; if(on_delay)on_delay(); }
enum { kDeviceStateIdle, kDeviceStateListening, kDeviceStateSpeaking };
struct Audio { bool available=true; bool WaitForPlaybackQueueEmpty(int) { return available; } };
struct Application {
    Audio audio; int state=kDeviceStateIdle; bool voice=false;
    static Application& GetInstance() { static Application app; return app; }
    int GetDeviceState() { return state; }
    bool IsVoiceDetected() { return voice; }
    Audio& GetAudioService() { return audio; }
};
std::vector<std::string> events;
bool prompt_ok=true;
struct AppBluetoothRequest { unsigned id; bool enabled; };
struct Stm32Link {
    std::atomic<unsigned> app_bluetooth_id_{1}; bool cancel=false;
    std::atomic<unsigned> app_bluetooth_pending_id_{1};
    std::string outcome="已经站稳，蓝牙控制已开启，可以用手机 App 操控了。";
    struct Snapshot { bool busy; };
    Snapshot GetMotionSnapshot() { return {false}; }
    std::string RequestMotion(const char*, unsigned) {
        events.push_back("motion");
        if(cancel) { app_bluetooth_id_=2; app_bluetooth_pending_id_=2; }
        return outcome;
    }
    bool AnnounceAppBluetooth(const AppBluetoothRequest&, bool success) {
        events.push_back(success?"server-speech":"server-failure-speech");return prompt_ok;
    }
    void SendAppBluetoothResult(unsigned, bool success) { events.push_back(success?"success":"failed"); }
    void RunAppBluetooth(const AppBluetoothRequest& request);
};
METHOD
int main() {
    Stm32Link link;
    link.RunAppBluetooth({1,true});
    assert((events==std::vector<std::string>{"motion","server-speech","success"}));
    assert(link.app_bluetooth_pending_id_==0 && link.app_bluetooth_id_==1);
    events.clear(); link.outcome="起立还没完成，蓝牙控制没有开启。";
    link.RunAppBluetooth({1,true});
    assert((events==std::vector<std::string>{"motion","failed","server-failure-speech"}));
    events.clear();link.outcome="已经站稳，蓝牙控制已开启，可以用手机 App 操控了。";prompt_ok=false;
    link.RunAppBluetooth({1,true});
    assert(events.back()=="failed");
    events.clear();prompt_ok=true;link.cancel=true;
    link.RunAppBluetooth({1,true});
    assert((events==std::vector<std::string>{"motion"}));
    assert(link.app_bluetooth_pending_id_==2);
    events.clear();link.cancel=false;link.app_bluetooth_id_=1;
    Application::GetInstance().state=kDeviceStateSpeaking;
    clock_tick=0;
    link.RunAppBluetooth({1,true});
    assert((events==std::vector<std::string>{"failed"}));
    assert(clock_tick>=4000);
    // The voice-entry reply is just finishing: wait, then announce connection.
    events.clear();clock_tick=0;
    on_delay=[](){if(clock_tick>=100)Application::GetInstance().state=kDeviceStateIdle;};
    link.RunAppBluetooth({1,true});
    assert((events==std::vector<std::string>{"motion","server-speech","success"}));
    assert(clock_tick>=100 && clock_tick<4000);
    // A superseding exit cancels a pending ON without old speech or motion.
    events.clear();Application::GetInstance().state=kDeviceStateSpeaking;
    on_delay=[&link](){link.app_bluetooth_id_=2;};
    link.RunAppBluetooth({1,true});
    assert(events.empty());
    on_delay=nullptr;link.app_bluetooth_id_=1;link.app_bluetooth_pending_id_=1;
    events.clear();Application::GetInstance().state=kDeviceStateIdle;
    link.outcome="手机移动控制已关闭，保持站立。";
    prompt_ok=false;
    link.RunAppBluetooth({1,false});
    assert((events==std::vector<std::string>{"motion","success","server-speech"}));
    assert(link.app_bluetooth_pending_id_==0);
}
'''.replace('METHOD', method)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            cpp, binary = path / 'entry.cpp', path / 'entry.exe'
            cpp.write_text(harness, encoding='utf-8')
            subprocess.run([compiler, '-std=c++14', '-finput-charset=UTF-8', '-fexec-charset=UTF-8',
                            str(cpp), '-o', str(binary)], check=True, capture_output=True, timeout=40)
            subprocess.run([str(binary)], check=True, capture_output=True, timeout=5)
