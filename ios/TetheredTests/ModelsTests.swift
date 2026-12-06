import XCTest
@testable import Tethered

/// The fixtures are real responses from the Tethered server (the same files the Android tests use),
/// so these tests fail if the app's models drift from the API.
final class ModelsTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: name, withExtension: "json"), "missing fixture \(name)")
        return try Data(contentsOf: url)
    }

    private func decode<T: Decodable>(_ type: T.Type, _ name: String) throws -> T {
        try APIClient.makeDecoder().decode(T.self, from: fixture(name))
    }

    private func encode<T: Encodable>(_ value: T) throws -> String {
        String(decoding: try APIClient.makeEncoder().encode(value), as: UTF8.self)
    }

    func testMe() throws {
        let me = try decode(Me.self, "me")
        XCTAssertEqual(me.firstName, "Ada")
        XCTAssertEqual(me.band?.provider, "demo")
        XCTAssertFalse(try XCTUnwrap(me.band).needsRelink)
        XCTAssertNotNil(me.settings.tz)
    }

    func testDashboard() throws {
        let d = try decode(Dashboard.self, "dashboard")
        XCTAssertTrue(d.linked)
        XCTAssertFalse((d.days ?? []).isEmpty)
        XCTAssertNotNil(d.overall)
        // dictionary keys may arrive camel-cased by the decoder; entry(in:) finds either spelling
        XCTAssertTrue(BaselineMetric.allCases.allSatisfy { $0.entry(in: d.baseline) != nil })
    }

    func testRightNow() throws {
        XCTAssertNotNil(try decode(NowResponse.self, "now").presence)
    }

    func testGroups() throws {
        let groups = try decode([GroupSummary].self, "groups")
        XCTAssertEqual(groups.first?.name, "Family")
        let detail = try decode(GroupDetail.self, "group_detail")
        XCTAssertEqual(detail.members.count, 2)
        XCTAssertTrue(detail.me.canInvite)
        XCTAssertTrue(detail.members.contains { $0.isSelf })
    }

    func testChat() throws {
        let messages = try decode([GroupMessage].self, "messages")
        XCTAssertTrue(messages.contains { $0.kind == "text" && $0.body == "hi" })
        XCTAssertEqual(messages.first { $0.kind == "nudge" }?.nudgeType, "general")
    }

    func testInvites() throws {
        let invite = try decode(Invite.self, "invite")
        XCTAssertTrue(invite.url.hasSuffix("/join/\(invite.code)"))
        XCTAssertEqual(invite.appUrl, "tethered://join/\(invite.code)")
        XCTAssertEqual(invite.uses, 0)
        let preview = try decode(InvitePreview.self, "invite_preview")
        XCTAssertEqual(preview.group.name, "Family")
        XCTAssertFalse(preview.alreadyMember)
        XCTAssertFalse(try decode(AcceptedInvite.self, "invite_accept").alreadyMember)
        XCTAssertEqual(try decode([Invite].self, "invites").count, 1)
    }

    func testSharingAndPause() throws {
        let s = try decode(Sharing.self, "sharing")
        XCTAssertEqual(s.levels["sleep"], "trend")
        XCTAssertNil(s.pausedUntil)
        let paused = try decode(Sharing.self, "sharing_paused")
        XCTAssertNotNil(DateText.date(paused.pausedUntil))       // pandas format: "2026-12-06 23:27:00-06:00"
        XCTAssertNotNil(try decode(PauseResponse.self, "pause").pausedUntil)
    }

    func testActivityAndNotifications() throws {
        let items = try decode([ActivityItem].self, "activity")
        XCTAssertNotNil(items.first { $0.kind == "status" }?.detail)
        XCTAssertNil(items.first { $0.kind == "nudge_sent" }?.detail)
        let n = try decode(NotificationsResponse.self, "notifications")
        XCTAssertGreaterThan(n.unread, 0)
        XCTAssertEqual(n.unread, n.items.filter { $0.readAt == nil }.count)
    }

    func testProfile() throws {
        let empty = try decode(HealthProfile.self, "profile_empty")
        XCTAssertEqual(empty.units, "metric")
        XCTAssertTrue(empty.conditions.isEmpty)
        let p = try decode(HealthProfile.self, "profile")
        XCTAssertEqual(p.units, "imperial")
        XCTAssertEqual(p.conditions, ["asthma"])
        XCTAssertEqual(p.goalSleepMin, 480)
    }

    func testMobility() throws {
        let start = try decode(MobilitySession.self, "mobility_start")
        XCTAssertEqual(start.steps?.map(\.movement), ["internal_rotation", "external_rotation"])
        XCTAssertEqual(start.timing?.setupS, 3)
        XCTAssertEqual(start.timing?.maxMoveS, 20)
        XCTAssertEqual(start.timing?.zeroS, 3)
        XCTAssertFalse(try XCTUnwrap(start.exercise).zero.isEmpty)
        XCTAssertTrue((start.steps ?? []).allSatisfy { !$0.instruction.isEmpty })     // "do" in the JSON
        let done = try decode(MobilitySession.self, "mobility_done")
        XCTAssertEqual(done.status, "done")
        XCTAssertNotNil(done.summary)
        XCTAssertTrue((done.results ?? []).contains { $0.movement == "external_rotation" && $0.angle != nil })
        XCTAssertEqual(try decode([MobilitySession].self, "mobility_history").count, 1)
    }

    func testBandCommands() throws {
        let got = try decode(BandCommands.self, "band_commands")
        XCTAssertEqual(got.pollMs, 1000)                                  // a check is running: poll every second
        XCTAssertEqual(got.commands.map(\.pattern), ["hold_done"])
        XCTAssertEqual(got.commands.first?.band, BandBuzz(pulse: false, seconds: 1))
    }

    func testRequestBodiesAreSnakeCase() throws {
        XCTAssertEqual(try encode(NudgeBody(toUser: 2, body: "hey", kind: "bedtime")), #"{"body":"hey","kind":"bedtime","to_user":2}"#)
        XCTAssertEqual(try encode(ReadBody(ids: nil)), "{}")                                // nil = mark all read
        XCTAssertEqual(try encode(SettingsUpdate(moveReminder: true)), #"{"move_reminder":true}"#)
        XCTAssertEqual(try encode(MobilityStep(movement: "flexion", start: 0, end: 1500)), #"{"end":1500,"movement":"flexion","start":0}"#)
    }

    func testOrgUserIdsMayBeNumbersOrStrings() throws {
        let json = #"{"users":[{"id":42,"email":"a@x.com"},{"id":"abc","linked_to":{"user_id":3,"name":"Cy"}}],"pagination":{}}"#
        let users = try APIClient.makeDecoder().decode(OrgUsers.self, from: Data(json.utf8))
        XCTAssertEqual(users.users.map(\.id), ["42", "abc"])
        XCTAssertEqual(users.users[1].linkedTo?.name, "Cy")
    }
}

final class HelpersTests: XCTestCase {
    func testDuration() {
        XCTAssertEqual(DateText.duration(minutes: 452), "7h 32m")
        XCTAssertEqual(DateText.duration(minutes: 45.4), "45m")
        XCTAssertEqual(DateText.duration(minutes: nil), "–")
    }

    func testParsesServerTimestamps() {
        XCTAssertNotNil(DateText.date("2026-12-04T22:10:00+00:00"))
        XCTAssertNotNil(DateText.date("2026-12-04T22:10:00Z"))
        XCTAssertNotNil(DateText.date("2026-12-04 22:10:00-06:00"))   // pandas str()
        XCTAssertNil(DateText.date("not a time"))
        XCTAssertNotNil(DateText.day("2026-12-04"))
    }

    func testBaselineFormatting() {
        XCTAssertEqual(BaselineMetric.sleepMin.format(480), "8h 0m")
        XCTAssertEqual(BaselineMetric.restingHr.format(54.6), "55 bpm")
        XCTAssertEqual(BaselineMetric.restingHrv.format(.nan), "–")
    }

    func testAPIErrorDetail() {
        XCTAssertEqual(APIClient.detail(from: Data(#"{"detail":"That invite code isn't valid anymore."}"#.utf8)),
                       "That invite code isn't valid anymore.")
        XCTAssertEqual(APIClient.detail(from: Data(#"{"detail":[{"type":"value_error","msg":"Value error, Birth date must be in the past."}]}"#.utf8)),
                       "Birth date must be in the past.")
        XCTAssertNil(APIClient.detail(from: Data("<html>Bad gateway</html>".utf8)))
    }

    @MainActor
    func testLinks() {
        let app = AppModel()
        app.setInvite(nil)
        app.handle(url: URL(string: "tethered://join/ABCD-2345")!)
        XCTAssertEqual(app.pendingInvite, "ABCD-2345")
        app.handle(url: URL(string: "https://tethered.example.com/join/WXYZ-6789")!)
        XCTAssertEqual(app.pendingInvite, "WXYZ-6789")
        app.open(link: "/groups/5")
        XCTAssertEqual(app.tab, .groups)
        XCTAssertEqual(app.groupsPath, [5])
        app.open(link: "/history")
        XCTAssertEqual(app.tab, .activity)
        app.setInvite(nil)
    }
}
