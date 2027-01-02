import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/auth_api.dart';
import '../../core/models.dart';
import '../../design_system/panel.dart';
import '../../design_system/theme.dart';
import '../../offline_queue/offline_queue_db.dart';
import '../dashboard/guard_dashboard.dart';
import '../gate/gate_selection.dart';

class GuardSignInScreen extends StatefulWidget {
  const GuardSignInScreen({
    super.key,
    this.api,
    this.operationalQueueDb,
    this.previewQueueDb,
    this.previewDeviceId = 'preview-guard-device-01',
  });

  final GuardAuthApi? api;
  final Future<OfflineQueueDb> Function()? operationalQueueDb;
  final Future<OfflineQueueDb> Function()? previewQueueDb;
  final String previewDeviceId;

  @override
  State<GuardSignInScreen> createState() => _GuardSignInScreenState();
}

class _GuardSignInScreenState extends State<GuardSignInScreen>
    with WidgetsBindingObserver {
  final emailController = TextEditingController();
  final passwordController = TextEditingController();
  final pairingKeyController = TextEditingController();
  final formKey = GlobalKey<FormState>();

  bool busy = false;
  bool previewActive = false;
  bool isOffline = false;
  int currentTabIndex = 0;
  String? error;
  String? deviceStatusMessage;
  String? policyFeedback;

  GuardSessionInfo? session;
  GuardMembership? selectedSociety;
  List<GateSummary> assignedGates = const [];
  GateSummary? selectedGate;
  EnrolledDeviceInfo? enrolledDevice;
  GateAuthorization? gateAuthorization;
  List<QueuedGateEvent> queuedEvents = const [];
  OfflineQueueDb? _operationalDb;
  OfflineQueueDb? _previewDb;
  Timer? _refreshTimer;

  static const _previewGuardUserId = '90000000-0000-4000-8000-000000000001';
  static const _previewMemberships = [
    GuardMembership(
      id: '80000000-0000-4000-8000-000000000001',
      societyId: '04100000-0000-4000-8000-000000000001',
      societyName: 'Amber Lantern Residency',
      roles: ['security_guard'],
      permissions: ['society:read', 'visitor:gate:operate'],
      hasGrantsContext: true,
    ),
    GuardMembership(
      id: '80000000-0000-4000-8000-000000000002',
      societyId: '04100000-0000-4000-8000-000000000002',
      societyName: 'Indigo Kite Towers',
      roles: ['security_guard'],
      permissions: ['society:read', 'visitor:gate:operate'],
      hasGrantsContext: true,
    ),
  ];

  QueueEventSource get _activeSource =>
      previewActive ? QueueEventSource.preview : QueueEventSource.operational;

  String? get _activeDeviceId =>
      previewActive ? widget.previewDeviceId : enrolledDevice?.deviceId;

  @override
  void initState() {
    super.initState();
    if (widget.api != null) {
      WidgetsBinding.instance.addObserver(this);
      unawaited(_runAuthLoad());
    }
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    if (widget.api != null) {
      WidgetsBinding.instance.removeObserver(this);
    }
    emailController.dispose();
    passwordController.dispose();
    pairingKeyController.dispose();
    unawaited(_operationalDb?.close());
    unawaited(_previewDb?.close());
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !busy && session != null) {
      unawaited(_runAuthLoad(choice: selectedSociety));
    }
  }

  Future<OfflineQueueDb> _ensureDb({required bool preview}) async {
    if (preview) {
      if (_previewDb != null) return _previewDb!;
      final opened = widget.previewQueueDb != null
          ? await widget.previewQueueDb!()
          : await OfflineQueueDb.openDefault(preview: true);
      _previewDb = opened;
      return opened;
    }
    if (_operationalDb != null) return _operationalDb!;
    final opened = widget.operationalQueueDb != null
        ? await widget.operationalQueueDb!()
        : await OfflineQueueDb.openDefault(preview: false);
    _operationalDb = opened;
    return opened;
  }

  Future<void> _reloadQueue() async {
    final activeSession = session;
    final society = selectedSociety;
    final gate = selectedGate;
    final deviceId = _activeDeviceId;
    if (activeSession == null ||
        society == null ||
        gate == null ||
        deviceId == null) {
      if (mounted) setState(() => queuedEvents = const []);
      return;
    }
    final source = _activeSource;
    if (source == QueueEventSource.operational && gateAuthorization == null) {
      return;
    }
    final db = await _ensureDb(preview: source == QueueEventSource.preview);
    final rows = await db.listEvents(
      source: source,
      guardUserId: activeSession.userId,
      deviceId: deviceId,
      societyId: society.societyId,
      gateId: gate.gateId,
    );
    if (mounted &&
        session == activeSession &&
        selectedSociety == society &&
        selectedGate == gate &&
        _activeDeviceId == deviceId &&
        _activeSource == source &&
        (source == QueueEventSource.preview || gateAuthorization != null)) {
      setState(() => queuedEvents = rows);
    }
  }

  Future<void> _submitSignInOrOut() async {
    if (busy) return;
    if (session != null) {
      await _runAuthLoad(leaving: true);
      return;
    }
    if (widget.api?.signedIn ?? false) {
      await _runAuthLoad();
      return;
    }
    if (formKey.currentState!.validate()) {
      await _runAuthLoad(signingIn: true);
    }
  }

  void _clearGateAndDeviceState() {
    assignedGates = const [];
    selectedGate = null;
    enrolledDevice = null;
    gateAuthorization = null;
    deviceStatusMessage = null;
    queuedEvents = const [];
    currentTabIndex = 0;
    pairingKeyController.clear();
  }

  Future<void> _runAuthLoad({
    GuardMembership? choice,
    bool signingIn = false,
    bool leaving = false,
  }) async {
    if (busy) return;
    final api = widget.api!;
    _refreshTimer?.cancel();

    setState(() {
      busy = true;
      error = null;
      policyFeedback = null;
      selectedSociety = null;
      _clearGateAndDeviceState();
      if (leaving || signingIn) session = null;
    });

    try {
      if (leaving) {
        await api.logout();
        session = null;
      } else if (signingIn) {
        session = await api.login(
          emailController.text,
          passwordController.text,
        );
        if (mounted) emailController.clear();
      } else if (choice != null) {
        final verified = await api.verifySocietySelection(choice);
        final gates = await api.fetchMyGateAssignments(verified);
        selectedSociety = verified;
        _clearGateAndDeviceState();
        assignedGates = gates;
      } else {
        session = await api.restore();
      }
      isOffline = api.networkOffline;
    } on GuardAuthFailure catch (failure) {
      isOffline = failure.isNetworkError || api.networkOffline;
      error = leaving
          ? 'Local session cleared. Server logout could not be confirmed.'
          : failure.message;
      if (!api.signedIn) {
        session = null;
        selectedSociety = null;
        _clearGateAndDeviceState();
      }
    } catch (_) {
      error =
          'Secure storage unavailable. Session change could not be confirmed.';
      if (!api.signedIn) {
        session = null;
        selectedSociety = null;
        _clearGateAndDeviceState();
      }
    } finally {
      if (mounted) {
        passwordController.clear();
        setState(() => busy = false);
        if (error == null && session != null) {
          _refreshTimer = Timer(
            api.remaining + const Duration(milliseconds: 100),
            () {
              if (mounted &&
                  WidgetsBinding.instance.lifecycleState ==
                      AppLifecycleState.resumed) {
                unawaited(_runAuthLoad(choice: selectedSociety));
              }
            },
          );
        }
      }
    }
  }

  Future<void> _selectLiveGate(GateSummary gate) async {
    final activeSession = session;
    final society = selectedSociety;
    final api = widget.api;
    if (activeSession == null || society == null || api == null) return;

    setState(() {
      selectedGate = gate;
      enrolledDevice = null;
      gateAuthorization = null;
      deviceStatusMessage = null;
      pairingKeyController.clear();
      queuedEvents = const [];
      policyFeedback = null;
      currentTabIndex = 0;
    });
    try {
      final device = await api.enrolledDeviceFor(
        userId: activeSession.userId,
        societyId: society.societyId,
        gateId: gate.gateId,
      );
      if (!_isCurrentGate(activeSession, society, gate)) return;
      setState(() => enrolledDevice = device);
    } catch (_) {
      if (!_isCurrentGate(activeSession, society, gate)) return;
      setState(
        () => deviceStatusMessage = 'Secure device storage is unavailable.',
      );
    }
  }

  bool _isCurrentGate(
    GuardSessionInfo activeSession,
    GuardMembership society,
    GateSummary gate,
  ) =>
      mounted &&
      session == activeSession &&
      selectedSociety == society &&
      selectedGate == gate;

  Future<void> _enrollDevice() async {
    final activeSession = session;
    final society = selectedSociety;
    final gate = selectedGate;
    final api = widget.api;
    if (activeSession == null ||
        society == null ||
        gate == null ||
        api == null) {
      return;
    }

    final pairingKey = pairingKeyController.text;
    pairingKeyController.clear();
    try {
      final enrolled = await api.enrollDevice(
        userId: activeSession.userId,
        societyId: society.societyId,
        gateId: gate.gateId,
        pairingKey: pairingKey,
      );
      if (!_isCurrentGate(activeSession, society, gate)) return;
      setState(() {
        isOffline = api.networkOffline;
        enrolledDevice = enrolled;
        gateAuthorization = null;
        deviceStatusMessage = 'Device enrolled and stored in secure storage.';
      });
    } on GuardAuthFailure catch (failure) {
      _handleGateFailure(activeSession, society, gate, failure);
    } catch (_) {
      if (!_isCurrentGate(activeSession, society, gate)) return;
      setState(
        () => deviceStatusMessage = 'Secure device storage is unavailable.',
      );
    }
  }

  Future<void> _authorizeGate() async {
    final activeSession = session;
    final society = selectedSociety;
    final gate = selectedGate;
    final api = widget.api;
    if (activeSession == null ||
        society == null ||
        gate == null ||
        api == null) {
      return;
    }

    try {
      final authz = await api.authorizeGate(
        userId: activeSession.userId,
        societyId: society.societyId,
        gateId: gate.gateId,
      );
      if (!_isCurrentGate(activeSession, society, gate)) return;
      if (authz.assignmentId != gate.assignmentId) {
        throw const GuardAuthFailure(
          'Assignment changed. Refresh assigned gates.',
          status: 403,
        );
      }
      setState(() {
        isOffline = api.networkOffline;
        gateAuthorization = authz;
        deviceStatusMessage =
            'Authorized at ${gate.name} (offline_admission_enabled: ${authz.offlineAdmissionEnabled}).';
      });
      unawaited(_reloadQueue());
    } on GuardAuthFailure catch (failure) {
      _handleGateFailure(activeSession, society, gate, failure);
    } catch (_) {
      _handleGateFailure(
        activeSession,
        society,
        gate,
        const GuardAuthFailure('Secure device storage is unavailable.'),
      );
    }
  }

  void _handleGateFailure(
    GuardSessionInfo activeSession,
    GuardMembership society,
    GateSummary gate,
    GuardAuthFailure failure,
  ) {
    if (!_isCurrentGate(activeSession, society, gate)) return;
    setState(() {
      isOffline = failure.isNetworkError || widget.api!.networkOffline;
      gateAuthorization = null;
      queuedEvents = const [];
      deviceStatusMessage = failure.message;
      if (!widget.api!.signedIn) {
        session = null;
        selectedSociety = null;
        _clearGateAndDeviceState();
        error = failure.message;
      }
    });
  }

  Future<void> _checkSnapshotPolicy() async {
    final activeSession = session;
    final society = selectedSociety;
    final gate = selectedGate;
    if (activeSession == null ||
        society == null ||
        gate == null ||
        gateAuthorization == null) {
      return;
    }
    try {
      final policy = await widget.api!.checkSnapshotPolicy(
        userId: activeSession.userId,
        societyId: society.societyId,
        gateId: gate.gateId,
      );
      if (!_isCurrentGate(activeSession, society, gate)) return;
      setState(() {
        isOffline = false;
        deviceStatusMessage =
            'Online snapshot policy v${policy.policyVersion}. Offline admission remains disabled.';
      });
    } on GuardAuthFailure catch (failure) {
      if (failure.status == 503 &&
          _isCurrentGate(activeSession, society, gate)) {
        setState(
          () => deviceStatusMessage =
              'Snapshot signing unavailable. Offline admission remains disabled.',
        );
      } else {
        _handleGateFailure(activeSession, society, gate, failure);
      }
    } catch (_) {
      _handleGateFailure(
        activeSession,
        society,
        gate,
        const GuardAuthFailure('Secure device storage is unavailable.'),
      );
    }
  }

  Future<void> _clearDeviceKey() async {
    final activeSession = session;
    final society = selectedSociety;
    final gate = selectedGate;
    final api = widget.api;
    if (activeSession == null ||
        society == null ||
        gate == null ||
        api == null) {
      return;
    }
    try {
      await api.clearEnrolledDevice(
        userId: activeSession.userId,
        societyId: society.societyId,
        gateId: gate.gateId,
      );
    } catch (_) {
      _handleGateFailure(
        activeSession,
        society,
        gate,
        const GuardAuthFailure('Could not clear this device credential.'),
      );
      return;
    }
    if (_isCurrentGate(activeSession, society, gate)) {
      setState(() {
        enrolledDevice = null;
        gateAuthorization = null;
        queuedEvents = const [];
        deviceStatusMessage = 'Local device key cleared from secure storage.';
      });
    }
  }

  void _enterPreview() {
    setState(() {
      previewActive = true;
      isOffline = true;
      error = null;
      policyFeedback = null;
      session = const GuardSessionInfo(
        userId: _previewGuardUserId,
        memberships: _previewMemberships,
      );
      selectedSociety = null;
      _clearGateAndDeviceState();
    });
  }

  void _selectPreviewSociety(GuardMembership choice) {
    setState(() {
      selectedSociety = choice;
      _clearGateAndDeviceState();
      assignedGates = previewGatesForSociety(choice.societyId);
      policyFeedback = null;
    });
  }

  void _clearPreviewSocietySelection() {
    setState(() {
      selectedSociety = null;
      _clearGateAndDeviceState();
      policyFeedback = null;
    });
  }

  void _exitPreview() {
    setState(() {
      previewActive = false;
      isOffline = false;
      error = null;
      policyFeedback = null;
      session = null;
      selectedSociety = null;
      _clearGateAndDeviceState();
    });
  }

  Future<void> _refreshAssignedGates() => _runAuthLoad(choice: selectedSociety);

  Future<void> _handleQueueEntry(ExpectedVisitor visitor) async {
    await _enqueueEvent(
      visitor: visitor,
      eventType: 'ENTRY',
      entryEventId: null,
    );
  }

  Future<void> _handleQueueExit(
    ExpectedVisitor visitor,
    String entryEventId,
  ) async {
    await _enqueueEvent(
      visitor: visitor,
      eventType: 'EXIT',
      entryEventId: entryEventId,
    );
  }

  Future<void> _enqueueEvent({
    required ExpectedVisitor visitor,
    required String eventType,
    required String? entryEventId,
  }) async {
    // Live admission and submission are unavailable. Synthetic records can only
    // enter the isolated preview queue, regardless of any backend policy value.
    if (!previewActive || !visitor.isPreviewMock) return;
    final activeSession = session;
    final society = selectedSociety;
    final gate = selectedGate;
    final deviceId = _activeDeviceId;
    if (activeSession == null || society == null || gate == null) return;

    if (deviceId == null) {
      setState(() {
        policyFeedback =
            'Enroll this device on the Gate tab before recording gate events.';
      });
      return;
    }

    try {
      final db = await _ensureDb(preview: true);
      if (!_isCurrentGate(activeSession, society, gate) || !previewActive) {
        return;
      }
      final queued = await db.enqueueGateEvent(
        source: QueueEventSource.preview,
        deviceId: deviceId,
        guardUserId: activeSession.userId,
        societyId: society.societyId,
        gateId: gate.gateId,
        visitId: visitor.visitId,
        passId: visitor.passId,
        passVersion: visitor.passVersion,
        eventType: eventType,
        snapshotId: visitor.snapshotId,
        elapsedMs: 1200,
        isApproved: visitor.isApproved,
        isPassExpired: visitor.isPassExpired,
        sessionExpired: false,
        offlineAdmissionEnabled: true,
        entryEventId: entryEventId,
        qrProof: eventType == 'ENTRY' ? 'synthetic-qr-${visitor.passId}' : null,
      );
      await _reloadQueue();
      if (_isCurrentGate(activeSession, society, gate) && previewActive) {
        setState(() {
          policyFeedback =
              'Queued ${queued.source.dbValue} $eventType (#${queued.deviceSeq}) locally in SQLite.';
        });
      }
    } on OfflinePolicyException catch (policyError) {
      if (_isCurrentGate(activeSession, society, gate) && previewActive) {
        setState(() => policyFeedback = policyError.message);
      }
    } on DuplicateReplayException catch (dupError) {
      if (_isCurrentGate(activeSession, society, gate) && previewActive) {
        setState(() => policyFeedback = dupError.message);
      }
    }
  }

  String _headlineForState() {
    if (selectedSociety != null && selectedGate != null) {
      return switch (currentTabIndex) {
        0 => 'Gate duty',
        1 => 'Visitors',
        2 => 'Offline queue',
        _ => 'Guard account',
      };
    }
    if (selectedSociety != null) return 'Choose gate';
    if (session != null) return 'Assigned societies';
    return 'Guard sign-in';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isPreviewOnlyConfig = widget.api == null;
    final hasActiveGateShell =
        !busy &&
        session != null &&
        selectedSociety != null &&
        selectedGate != null;
    final pendingCount = queuedEvents
        .where((event) => event.status == QueueEventStatus.pending)
        .length;

    return Scaffold(
      bottomNavigationBar: hasActiveGateShell
          ? NavigationBar(
              selectedIndex: currentTabIndex,
              onDestinationSelected: (index) {
                setState(() => currentTabIndex = index);
                if (index == 2) unawaited(_reloadQueue());
              },
              destinations: const [
                NavigationDestination(
                  icon: Icon(Icons.sensor_door_outlined),
                  selectedIcon: Icon(Icons.sensor_door),
                  label: 'Gate',
                ),
                NavigationDestination(
                  icon: Icon(Icons.badge_outlined),
                  selectedIcon: Icon(Icons.badge),
                  label: 'Visitors',
                ),
                NavigationDestination(
                  icon: Icon(Icons.sync_outlined),
                  selectedIcon: Icon(Icons.sync),
                  label: 'Queue',
                ),
                NavigationDestination(
                  icon: Icon(Icons.person_outline),
                  selectedIcon: Icon(Icons.person),
                  label: 'Account',
                ),
              ],
            )
          : null,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      DecoratedBox(
                        decoration: BoxDecoration(
                          color: navy,
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: const Padding(
                          padding: EdgeInsets.all(10),
                          child: Icon(
                            Icons.shield_outlined,
                            size: 24,
                            color: Colors.white,
                          ),
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'Security portal',
                              style: theme.textTheme.labelLarge?.copyWith(
                                color: teal,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            Text(
                              _headlineForState(),
                              style: theme.textTheme.headlineSmall?.copyWith(
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 18),
                  if (busy)
                    const LinearProgressIndicator(
                      semanticsLabel: 'Checking guard session',
                    )
                  else if (session != null) ...[
                    if (previewActive)
                      const Padding(
                        padding: EdgeInsets.only(bottom: 12),
                        child: StatusPill(
                          'Mock preview • Isolated preview DB (never synced)',
                          tone: StatusTone.warning,
                        ),
                      ),
                    if (hasActiveGateShell) ...[
                      ConnectivityBanner(
                        isOffline: isOffline,
                        pendingCount: pendingCount,
                        onRetry: previewActive ? null : _refreshAssignedGates,
                      ),
                      const SizedBox(height: 14),
                      if (currentTabIndex == 0)
                        GateSelectionView(
                          membership: selectedSociety!,
                          gates: assignedGates,
                          isPreview: previewActive,
                          selectedGate: selectedGate,
                          enrolledDevice: enrolledDevice,
                          gateAuthorization: gateAuthorization,
                          pairingKeyController: pairingKeyController,
                          deviceStatusMessage: deviceStatusMessage,
                          onEnrollDevice: _enrollDevice,
                          onAuthorizeGate: _authorizeGate,
                          onCheckSnapshot: _checkSnapshotPolicy,
                          onClearDeviceKey: _clearDeviceKey,
                          onCheckBoundary: previewActive
                              ? null
                              : _refreshAssignedGates,
                          onSelectGate: (gate) {
                            if (previewActive) {
                              setState(() {
                                selectedGate = gate;
                                policyFeedback = null;
                                currentTabIndex = 1;
                              });
                              unawaited(_reloadQueue());
                            } else {
                              unawaited(_selectLiveGate(gate));
                            }
                          },
                          onSwitchSociety: () {
                            if (previewActive) {
                              _clearPreviewSocietySelection();
                            } else {
                              unawaited(_runAuthLoad());
                            }
                          },
                        )
                      else if (currentTabIndex == 1)
                        ExpectedVisitorsView(
                          membership: selectedSociety!,
                          gate: selectedGate!,
                          visitors: previewActive
                              ? previewExpectedVisitors(
                                  selectedSociety!.societyId,
                                )
                              : const [],
                          queuedEvents: queuedEvents,
                          policyFeedback: policyFeedback,
                          onQueueEntry: _handleQueueEntry,
                          onQueueExit: _handleQueueExit,
                        )
                      else if (currentTabIndex == 2)
                        OfflineQueueView(
                          membership: selectedSociety!,
                          gate: selectedGate!,
                          queuedEvents: queuedEvents,
                          guardUserId: session!.userId,
                          deviceId: _activeDeviceId,
                          isPreview: previewActive,
                        )
                      else
                        GuardAccountView(
                          guardUserId: session!.userId,
                          membership: selectedSociety!,
                          gate: selectedGate,
                          enrolledDevice: enrolledDevice,
                          gateAuthorization: gateAuthorization,
                          isPreview: previewActive,
                          onChangeGate: () => setState(() {
                            selectedGate = null;
                            enrolledDevice = null;
                            gateAuthorization = null;
                            deviceStatusMessage = null;
                            queuedEvents = const [];
                            currentTabIndex = 0;
                            policyFeedback = null;
                          }),
                          onSwitchSociety: () {
                            if (previewActive) {
                              _clearPreviewSocietySelection();
                            } else {
                              unawaited(_runAuthLoad());
                            }
                          },
                          onSignOut: previewActive
                              ? _exitPreview
                              : _submitSignInOrOut,
                        ),
                    ] else if (selectedSociety != null) ...[
                      GateSelectionView(
                        membership: selectedSociety!,
                        gates: assignedGates,
                        isPreview: previewActive,
                        onCheckBoundary: previewActive
                            ? null
                            : _refreshAssignedGates,
                        onSelectGate: (gate) {
                          if (previewActive) {
                            setState(() {
                              selectedGate = gate;
                              policyFeedback = null;
                              currentTabIndex = 1;
                            });
                            unawaited(_reloadQueue());
                          } else {
                            unawaited(_selectLiveGate(gate));
                          }
                        },
                        onSwitchSociety: () {
                          if (previewActive) {
                            _clearPreviewSocietySelection();
                          } else {
                            unawaited(_runAuthLoad());
                          }
                        },
                      ),
                      const SizedBox(height: 18),
                      FilledButton(
                        onPressed: previewActive
                            ? _exitPreview
                            : _submitSignInOrOut,
                        child: Text(
                          previewActive ? 'Exit preview' : 'Sign out',
                        ),
                      ),
                    ] else ...[
                      if (error != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: Text(
                            error!,
                            style: TextStyle(color: theme.colorScheme.error),
                          ),
                        ),
                      if (session!.memberships.isEmpty)
                        const Panel(
                          'No active society assignments',
                          [
                            Text(
                              'Your account has no active society memberships. Contact your society administrator.',
                            ),
                          ],
                          tagTone: StatusTone.danger,
                        )
                      else
                        Panel(
                          'Your societies',
                          [
                            const Text(
                              'Select your active society shift to load assigned gates and scoped offline records.',
                            ),
                            for (final membership in session!.memberships) ...[
                              FilledButton(
                                onPressed: previewActive
                                    ? () => _selectPreviewSociety(membership)
                                    : !membership.canOperateGate
                                    ? null
                                    : () => _runAuthLoad(choice: membership),
                                child: Text(membership.displaySocietyName),
                              ),
                              if (!membership.canOperateGate)
                                const StatusPill(
                                  'Missing visitor:gate:operate grant',
                                  tone: StatusTone.warning,
                                ),
                            ],
                          ],
                          tag: '${session!.memberships.length} active',
                        ),
                      const SizedBox(height: 12),
                      if (!previewActive)
                        OutlinedButton.icon(
                          onPressed: () => _runAuthLoad(),
                          icon: const Icon(Icons.refresh),
                          label: const Text('Refresh societies'),
                        ),
                      const SizedBox(height: 18),
                      FilledButton(
                        onPressed: previewActive
                            ? _exitPreview
                            : _submitSignInOrOut,
                        child: Text(
                          previewActive ? 'Exit preview' : 'Sign out',
                        ),
                      ),
                    ],
                  ] else ...[
                    Panel(
                      'Guard authentication',
                      [
                        if (widget.api?.origin.scheme == 'http')
                          const StatusPill(
                            'Local development • Synthetic guard accounts only',
                            tone: StatusTone.neutral,
                          ),
                        if (isPreviewOnlyConfig)
                          const Text(
                            'Mock preview mode • Configure API_ORIGIN to enable real guard login.',
                          ),
                        Form(
                          key: formKey,
                          child: Column(
                            children: [
                              TextFormField(
                                controller: emailController,
                                enabled: !isPreviewOnlyConfig,
                                keyboardType: TextInputType.emailAddress,
                                autocorrect: false,
                                textInputAction: TextInputAction.next,
                                decoration: const InputDecoration(
                                  labelText: 'Guard email',
                                ),
                                validator: (v) =>
                                    RegExp(
                                          r'^[^@\s]+@[^@\s]+\.[^@\s]+$',
                                        ).hasMatch(v!.trim()) &&
                                        v.trim().length <= 150
                                    ? null
                                    : 'Enter a valid email address.',
                              ),
                              const SizedBox(height: 14),
                              TextFormField(
                                controller: passwordController,
                                enabled: !isPreviewOnlyConfig,
                                obscureText: true,
                                autocorrect: false,
                                enableSuggestions: false,
                                onFieldSubmitted: (_) => _submitSignInOrOut(),
                                decoration: const InputDecoration(
                                  labelText: 'Password',
                                ),
                                validator: (v) => v!.isEmpty || v.length > 1024
                                    ? 'Enter your password.'
                                    : null,
                              ),
                            ],
                          ),
                        ),
                        if (error != null)
                          Semantics(
                            liveRegion: true,
                            child: Text(
                              error!,
                              style: TextStyle(color: theme.colorScheme.error),
                            ),
                          ),
                        FilledButton(
                          onPressed: isPreviewOnlyConfig
                              ? _enterPreview
                              : _submitSignInOrOut,
                          child: Text(
                            isPreviewOnlyConfig
                                ? 'Explore guard preview'
                                : widget.api!.signedIn
                                ? 'Retry session'
                                : 'Sign in',
                          ),
                        ),
                      ],
                      tag: isPreviewOnlyConfig
                          ? 'Preview mode'
                          : 'Email / Password',
                      tagTone: isPreviewOnlyConfig
                          ? StatusTone.warning
                          : StatusTone.success,
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
