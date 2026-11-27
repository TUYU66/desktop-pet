package com.xiaozhi.modules.reminder;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.UUID;
import static org.junit.jupiter.api.Assertions.*;

/** Execute real SQL against an isolated database; never connect to the user's DB. */
class ReminderRoundTest {
    JdbcTemplate jdbc;
    ReminderStore store;
    @BeforeEach void setup() {
        jdbc=new JdbcTemplate(new DriverManagerDataSource("jdbc:h2:mem:"+UUID.randomUUID()+";MODE=MySQL;DB_CLOSE_DELAY=-1","sa",""));
        jdbc.execute("CREATE TABLE user_reminder(id VARCHAR(64) PRIMARY KEY,user_id BIGINT,device_id VARCHAR(64),title VARCHAR(120),status VARCHAR(32),due_at BIGINT DEFAULT 1000,next_attempt_at BIGINT DEFAULT 1000,expires_at BIGINT DEFAULT 1801000,version BIGINT DEFAULT 0,attempt_id VARCHAR(64),last_error VARCHAR(200),created_at BIGINT DEFAULT 0,updated_at BIGINT DEFAULT 0,initial_seconds BIGINT DEFAULT 0,plan_id VARCHAR(64),delivery_count INT DEFAULT 0,ack_deadline BIGINT DEFAULT 0,requested_at BIGINT DEFAULT 1000,task_id VARCHAR(64),original_due_at BIGINT DEFAULT 1000,scheduled_at BIGINT DEFAULT 1000,round_started_at BIGINT DEFAULT 0,history_deleted BOOLEAN DEFAULT FALSE,followup_stage BIGINT DEFAULT 0,followup_token VARCHAR(64))");
        jdbc.execute("CREATE TABLE reminder_growth_day(user_id BIGINT,ring_day DATE,reminder_id VARCHAR(64),round_started_at BIGINT,ring_started_at BIGINT,confirmed_at BIGINT,PRIMARY KEY(user_id,ring_day))");
        jdbc.execute("CREATE TABLE companion_reminder_delivery(user_id BIGINT,attempt_id VARCHAR(64),PRIMARY KEY(user_id,attempt_id))");
        jdbc.update("INSERT INTO user_reminder(id,user_id,device_id,title,status) VALUES ('id',7,'device','喝水','scheduled')");
        store=new ReminderStore(jdbc);
    }
    Reminder item() { return store.get(7,"id"); }

    private void addReminder(String id, long due) {
        jdbc.update("INSERT INTO user_reminder(id,user_id,device_id,title,status,due_at,next_attempt_at,expires_at) VALUES (?,7,'device','喝水','scheduled',?,?,?)",
            id,due,due,due+ReminderStore.GRACE_MS);
    }

    private Reminder ring(String id, long at) {
        var item = store.get(7, id);
        String attempt = UUID.randomUUID().toString();
        assertTrue(store.claim(item, attempt, at));
        return store.start(7, id, item.dueAt(), attempt, at);
    }

    @Test void growthUsesTheFirstDeviceAlarmAndOnlyOneConfirmationPerBeijingDay() {
        LocalDate day = LocalDate.of(2026,11,23);
        long at = Instant.parse("2026-11-22T16:00:00Z").toEpochMilli();
        addReminder("popup", at);
        var popup = store.get(7,"popup");
        assertThrows(ReminderStore.Conflict.class, () -> store.start(7,"popup",at,null,at));
        store.act(7,"popup",popup.version(),"confirm",300,at+1000);
        assertTrue(store.growthAwards(7,day).isEmpty());

        addReminder("first",at+2000);
        var first = ring("first",at+2000);
        addReminder("second",at+3000);
        var second = ring("second",at+3000);
        store.act(7,"second",second.version(),"confirm",300,at+4000);
        assertTrue(store.growthAwards(7,day).isEmpty());
        long confirmation = at+46999;
        var done = store.act(7,"first",first.version(),"confirm",300,confirmation);
        assertEquals(done,store.act(7,"first",first.version(),"confirm",300,confirmation+1));
        assertEquals(List.of(new ReminderStore.GrowthAward(day.toString(),confirmation)),store.growthAwards(7,day));
    }

    @Test void voiceGraceDoesNotExtendTheGrowthDeadlineAndTheNextDayCanEarn() {
        LocalDate day = LocalDate.of(2026,11,23);
        long at = Instant.parse("2026-11-23T00:00:00Z").toEpochMilli();
        addReminder("first",at);
        var first = ring("first",at);
        store.listening(7,"first",first.attemptId(),at+44000);
        var extended = store.get(7,"first");
        assertTrue(extended.ackDeadline()>at+45000);
        store.act(7,"first",extended.version(),"confirm",300,at+45000);
        addReminder("second",at+46000);
        var later = ring("second",at+46000);
        store.act(7,"second",later.version(),"confirm",300,at+47000);
        assertTrue(store.growthAwards(7,day).isEmpty());

        long nextDay = at+86400000;
        addReminder("next-day",nextDay);
        var next = ring("next-day",nextDay);
        store.act(7,"next-day",next.version(),"confirm",300,nextDay+1);
        assertEquals(List.of(new ReminderStore.GrowthAward(day.plusDays(1).toString(),nextDay+1)),store.growthAwards(7,day));
    }

    @Test void aRetryOrSnoozeDoesNotQualifyInPlaceOfTheFirstRing() {
        LocalDate day = LocalDate.of(2026,11,23);
        long at = Instant.parse("2026-11-23T00:00:00Z").toEpochMilli();
        addReminder("first",at);
        ring("first",at);
        store.due(at+45000);
        store.due(at+345000);
        var retried = ring("first",at+345000);
        assertEquals(2,retried.deliveryCount());
        var snoozed = store.act(7,"first",retried.version(),"snooze",300,at+346000);
        var resumed = ring("first",snoozed.dueAt());
        assertEquals(1,resumed.deliveryCount());
        store.act(7,"first",resumed.version(),"confirm",300,snoozed.dueAt()+1000);
        assertTrue(store.growthAwards(7,day).isEmpty());
    }
    @Test void onlyClaimedHardwareStartsTheWindowAndLateReceiptCannotExtendIt() {
        var scheduled = item();
        assertThrows(ReminderStore.Conflict.class, () -> store.start(7,"id",1000,null,2000));
        assertTrue(store.claim(scheduled,"attempt",2100));
        assertEquals(0,item().deliveryCount()); assertEquals(0,item().ackDeadline());
        assertThrows(ReminderStore.Conflict.class, () -> store.start(7,"id",1000,"wrong",2200));
        var started = store.start(7,"id",1000,"attempt",9000);
        assertEquals(1,started.deliveryCount()); assertEquals(54000,started.ackDeadline());
        assertEquals(0,store.spokenReminderCount(7));
        store.finish(scheduled,"attempt","sent",null,15000);
        store.finish(scheduled,"attempt","sent",null,15001);
        assertEquals(1,store.spokenReminderCount(7));
        assertEquals(0,store.spokenReminderCount(8));
        assertEquals(1,item().deliveryCount()); assertEquals(54000,item().ackDeadline());
        assertEquals(54000,store.start(7,"id",1000,"attempt",16000).ackDeadline());
    }
    @Test void threeFortyFiveSecondRoundsHaveTwoFiveMinuteWaitsThenExpire() {
        long start=2000;
        for(int round=1;round<=3;round++) {
            var current=ring("id",start);
            assertEquals(round,current.deliveryCount());
            store.due(start+44999); assertEquals("awaiting_confirmation",item().status());
            store.due(start+45000);
            if(round==3) { assertEquals("expired",item().status()); break; }
            assertEquals("retry_pending",item().status());
            assertEquals(start+345000,item().nextAttemptAt());
            store.due(start+344999); assertEquals("retry_pending",item().status());
            start+=345000; store.due(start); assertEquals("scheduled",item().status());
        }
        assertTrue(store.due(start+3600000).isEmpty());
        assertEquals(3,item().deliveryCount());
    }
    @Test void confirmationDuringSpeechWinsOverLateDeliveryReceiptAndDuplicateClick() {
        var before=item(); assertTrue(store.claim(before,"attempt",2000));
        var done=store.act(7,"id",item().version(),"confirm",300,2100);
        assertEquals("completed",done.status());
        store.finish(before,"attempt","sent",null,10000);
        assertEquals("completed",item().status());
        assertEquals(done,store.act(7,"id",0,"confirm",300,11000));
        store.pruneFinishedHistory(20_000 + ReminderStore.FINISHED_RETENTION_MS);
        assertEquals(1,store.spokenReminderCount(7));
    }
    @Test void snoozeIsFreshCycleAndDuplicateOrOldRoundCannotMoveItAgain() {
        var old=ring("id",2000);
        var later=store.act(7,"id",old.version(),"snooze",300,3000);
        assertEquals(303000,later.dueAt()); assertEquals(0,later.deliveryCount());
        assertEquals(0,later.ackDeadline()); assertEquals(0,later.roundStartedAt());
        assertThrows(ReminderStore.Conflict.class,()->store.act(7,"id",old.version(),"snooze",300,4000));
        assertThrows(ReminderStore.Conflict.class,()->store.start(7,"id",1000,old.attemptId(),5000));
    }
    @Test void offlineTransportRetriesDoNotConsumeNotificationRounds() {
        var before=item(); assertTrue(store.claim(before,"attempt",2000));
        store.finish(before,"attempt","retry","设备离线",3000);
        assertEquals(0,item().deliveryCount()); assertEquals(0,item().ackDeadline());
        store.due(1802000);
        assertEquals("delivery_unknown",item().status()); assertEquals(0,item().deliveryCount());
    }
    @Test void oldOfflineBacklogIsNotSpokenAsFreshNotificationsOnReconnect() {
        assertTrue(store.due(301001).isEmpty());
        assertEquals("delivery_unknown",item().status());
        assertEquals(0,item().deliveryCount());
        assertTrue(item().lastError().contains("未成功送达"));
    }
    @Test void voiceProcessingGraceIsBoundedAndAttemptScoped() {
        assertTrue(store.claim(item(),"attempt",2000));
        store.start(7,"id",1000,"attempt",2000);
        store.listening(7,"id","wrong",46000); assertEquals(47000,item().ackDeadline());
        store.listening(7,"id","attempt",46000); assertEquals(56000,item().ackDeadline());
        store.listening(7,"id","attempt",55000); assertEquals(57000,item().ackDeadline());
        store.listening(7,"id","attempt",56000); assertEquals(57000,item().ackDeadline());
    }
    @Test void notYetDueReminderCannotBeAcknowledgedOrStartedEarly() {
        assertThrows(ReminderStore.Conflict.class,()->store.act(7,"id",0,"confirm",300,999));
        assertTrue(store.claim(item(),"attempt",999));
        assertThrows(ReminderStore.Conflict.class,()->store.start(7,"id",1000,"attempt",999));
    }
    @Test void expiredRemindersRemainCountedAndCanBeConfirmedOrRearranged() {
        jdbc.update("UPDATE user_reminder SET status='expired',delivery_count=3");
        assertEquals(1,store.unanswered(7));
        var moved=store.act(7,"id",0,"snooze",300,2000);
        assertEquals("scheduled",moved.status()); assertEquals(0,moved.deliveryCount());
        assertEquals(302000,moved.dueAt());
    }
    @Test void unresolvedOverdueRemindersAreNotSilentlyPrunedAfterSevenDays() {
        jdbc.update("UPDATE user_reminder SET status='expired',delivery_count=3");
        store.pruneFinishedHistory(8*24*60*60_000L);
        assertEquals("expired",item().status()); assertEquals(1,store.unanswered(7));
        jdbc.update("UPDATE user_reminder SET status='completed'");
        store.pruneFinishedHistory(8*24*60*60_000L);
        assertThrows(IllegalArgumentException.class,()->item());
    }
}
