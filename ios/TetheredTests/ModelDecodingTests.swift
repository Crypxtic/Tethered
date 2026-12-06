import XCTest
@testable import Tethered

/// The app decodes the server's snake_case JSON; these samples mirror app/api.py and app/groups.py.
final class ModelDecodingTests: XCTestCase {
    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return try d.decode(T.self, from: Data(json.utf8))
    }

    func testMe() throws {
        let me = try decode(Me.self, """
        {"id": 7, "name": "Ana Diaz", "email": "ana@example.com", "onboarded": true,
         "band": {"provider": "demo", "auth_mode": null, "external_id": null, "linked_at": "2026-12-01T10:00:00+00:00",
                  "last_synced_at": null, "status": "ok"},
         "has_profile": false, "sensorbio_available": false, "org_available": false, "sdk_available": true,
         "org_request": false, "is_admin": false,
         "settings": {"bedtime_reminder": true, "move_reminder": false, "water_reminder": true, "tz": "America/Chicago"}}
        """)
        XCTAssertEqual(me.band?.provider, "demo")
        XCTAssertEqual(me.sdkAvailable, true)
        XCTAssertEqual(me.settings.moveReminder, false)
        XCTAssertEqual(me.settings.tz, "America/Chicago")
    }

    func testMeFromOlderServerWithoutSDKFlag() throws {
        let me = try decode(Me.self, """
        {"id": 1, "name": "A", "email": null, "onboarded": false, "band": null, "has_profile": false,
         "sensorbio_available": false, "org_available": false, "org_request": false, "is_admin": false, "settings": {}}
        """)
        XCTAssertNil(me.sdkAvailable)
    }

    func testDashboardWithFloatsAndNulls() throws {
        let d = try decode(Dashboard.self, """
        {"linked": true, "source": "demo", "status": "ok", "as_of": "2026-12-01", "note": null,
         "goals": {"steps": 8000, "sleep_min": 480}, "scores": {"sleep": 71.0, "recovery": null, "activity": 64.5},
         "today": {"steps": 5321.0},
         "sleep": {"date": "2026-12-01", "score": 70, "start": "2026-11-30T23:41:00-06:00", "end": "2026-12-01T06:50:00-06:00",
                   "asleep_min": 402.0, "deep_min": 61, "light_min": 250, "rem_min": 91, "awake_min": 28, "efficiency": null},
         "vitals": {"resting_hr": 58.0, "hrv": 41.2, "spo2": null, "resp_rate": null, "heart_rate": 72, "heart_rate_at": null},
         "device": {"type": "Sensor Bio band", "battery": 80, "last_upload": "2026-12-01T12:00:00+00:00"},
         "days": [{"date": "2026-11-30", "steps": 9000.0, "sleep_min": 300.0, "resting_hr": 60.0, "resting_hrv": 35.0,
                   "sleep_score": 50.0, "recovery_score": 40.0, "activity_score": 70.0, "bed_hour": 23.5}],
         "history_days": 9, "baseline": {"sleep_min": {"value": 450}},
         "overall": {"state": "off", "text": "A bit off lately", "categories": ["sleep"]},
         "signals": [{"kind": "sleep_low", "category": "sleep", "severity": 2, "text": "You slept less than usual"}]}
        """)
        XCTAssertEqual(d.scores?.activity, 64.5)
        XCTAssertEqual(d.vitals?.restingHr, 58)
        XCTAssertEqual(d.days?.first?.sleepMin, 300)
        XCTAssertNotNil(d.days?.first?.day)
        XCTAssertEqual(d.overall?.state, "off")
        XCTAssertEqual(d.signals?.first?.severity, 2)
    }

    func testUnlinkedDashboard() throws {
        let d = try decode(Dashboard.self, #"{"linked": false}"#)
        XCTAssertFalse(d.linked)
        XCTAssertNil(d.days)
    }

    func testGroupDetail() throws {
        let g = try decode(GroupDetail.self, """
        {"group": {"id": 2, "name": "Walk buddies", "kind": "peer", "created_at": "2026-11-27T08:00:00+00:00"},
         "me": {"role": "peer", "can_invite": true},
         "members": [
           {"user_id": 1, "name": "Maya", "role": "peer", "is_self": false, "has_band": true, "tracked": true,
            "paused": false, "presence": {"status": "active", "label": "Working out", "emoji": "⚡"},
            "bedtime": {"usual_time": "23:15", "source": "personal", "in_window": false, "past": false},
            "overall": {"state": "rough", "text": "Having a rough stretch"},
            "signals": [{"category": "sleep", "day": "2026-11-30", "text": "Sleep's been rough", "severity": null}],
            "stale": false, "last_nudge_at": null, "nudge_ideas": ["Want to grab coffee?"],
            "bedtime_nudge": {"available": false, "reason": "not_yet", "usual_time": "23:15", "sent_at": null, "ideas": ["Sleep well!"]}},
           {"user_id": 3, "name": "Sam", "role": "peer", "is_self": true, "has_band": false, "tracked": false}
         ]}
        """)
        XCTAssertEqual(g.members.count, 2)
        XCTAssertEqual(g.members[0].presence?.label, "Working out")
        XCTAssertEqual(g.members[0].bedtimeNudge?.reason, "not_yet")
        XCTAssertTrue(g.members[1].isSelf)
        XCTAssertTrue(g.me.canInvite)
    }

    func testSDKToken() throws {
        let t = try decode(SDKToken.self, """
        {"organization_id": "org_1", "sdk_token": "sbst_abc", "expires_at": null, "expires_in_seconds": 300, "user_id": "tethered-7"}
        """)
        XCTAssertEqual(t.sdkToken, "sbst_abc")
        XCTAssertEqual(t.userId, "tethered-7")
    }

    func testNudgeBodyEncodesSnakeCase() throws {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        let json = String(decoding: try e.encode(NudgeBody(toUser: 3, body: "Hi", kind: "general")), as: UTF8.self)
        XCTAssertTrue(json.contains("\"to_user\":3"))
    }

    func testAPIErrorDetail() {
        XCTAssertEqual(APIClient.detail(from: Data(#"{"detail": "Not signed in."}"#.utf8)), "Not signed in.")
        XCTAssertEqual(APIClient.detail(from: Data(#"{"detail": [{"msg": "Value error, Birth date must be in the past."}]}"#.utf8)),
                       "Birth date must be in the past.")
    }

    func testDateParsing() {
        XCTAssertNotNil(DateText.date("2026-12-01T12:00:00+00:00"))
        XCTAssertNotNil(DateText.date("2026-11-30 09:30:00-06:00"))
        XCTAssertEqual(DateText.duration(minutes: 452), "7h 32m")
        XCTAssertEqual(DateText.duration(minutes: 45), "45m")
    }
}
