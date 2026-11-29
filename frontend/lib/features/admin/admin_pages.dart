import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/format.dart';
import '../../core/l10n_ext.dart';
import '../../core/theme/app_theme.dart';
import '../../core/widgets/details_sheet.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../models/account.dart';
import '../../models/admin.dart';
import '../../services/gaia_api.dart';
import '../../state/admin_controller.dart';
import '../auth/auth_widgets.dart';

Future<bool> _launchExternal(Uri uri) async {
  try {
    return await launchUrl(uri, mode: LaunchMode.externalApplication);
  } catch (_) {
    return false;
  }
}

/// Entry point from the app bar: owns the [AdminController] and switches login <-> dashboard.
class AdminFlow extends StatelessWidget {
  const AdminFlow({super.key, this.openUrl = _launchExternal});

  /// Opens the Android SMS app; tests inject a fake.
  final UrlOpener openUrl;

  @override
  Widget build(BuildContext context) {
    return ChangeNotifierProvider(
      create: (ctx) => AdminController(api: ctx.read<GaiaApi>(), openUrl: openUrl),
      child: Consumer<AdminController>(
        builder: (context, c, _) => c.loggedIn ? const AdminDashboard() : const AdminLoginPage(),
      ),
    );
  }
}

class AdminLoginPage extends StatefulWidget {
  const AdminLoginPage({super.key});

  @override
  State<AdminLoginPage> createState() => _AdminLoginPageState();
}

class _AdminLoginPageState extends State<AdminLoginPage> {
  final _form = GlobalKey<FormState>();
  final _user = TextEditingController();
  final _pass = TextEditingController();

  @override
  void dispose() {
    _user.dispose();
    _pass.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<AdminController>();
    return AuthScaffold(
      showBack: true,
      title: l10n.adminLoginTitle,
      child: AuthCard(
        child: Form(
          key: _form,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextFormField(
                key: const Key('admin_user'),
                controller: _user,
                autocorrect: false,
                textInputAction: TextInputAction.next,
                decoration: InputDecoration(
                  labelText: l10n.adminUsername,
                  prefixIcon: const Icon(Icons.admin_panel_settings_outlined),
                ),
                validator: (v) => (v == null || v.trim().isEmpty) ? l10n.validationRequired : null,
              ),
              const SizedBox(height: 14),
              PasswordField(
                key: const Key('admin_pass'),
                controller: _pass,
                label: l10n.adminPassword,
                textInputAction: TextInputAction.done,
                validator: (v) => (v == null || v.isEmpty) ? l10n.validationRequired : null,
              ),
              const SizedBox(height: GaiaSpacing.md),
              if (c.loginError != null)
                InlineError(authErrorText(l10n, c.loginError == 'invalid' ? 'invalid' : c.loginError!)),
              BusyButton(
                label: l10n.signIn,
                busy: c.busy,
                onPressed: () {
                  if (_form.currentState!.validate()) c.login(_user.text, _pass.text);
                },
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class AdminDashboard extends StatelessWidget {
  const AdminDashboard({super.key});

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<AdminController>();
    final p = context.palette;
    return Scaffold(
      appBar: AppBar(
        title: Text(l10n.adminDashboard),
        leading: IconButton(
          onPressed: () {
            c.logout();
            Navigator.of(context).maybePop();
          },
          icon: const Icon(Icons.arrow_back_rounded),
        ),
        actions: [
          IconButton(onPressed: c.refreshAll, icon: const Icon(Icons.refresh_rounded)),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: c.refreshAll,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(
            GaiaSpacing.md,
            GaiaSpacing.xs,
            GaiaSpacing.md,
            GaiaSpacing.xl,
          ),
          children: [
            Row(
              children: [
                Expanded(
                  child: StatCard(
                    label: l10n.statActiveUsers,
                    value: '${c.overview.activeUsers}',
                    icon: Icons.groups_rounded,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: StatCard(
                    label: l10n.statPending,
                    value: '${c.overview.pendingRequests}',
                    icon: Icons.hourglass_top_rounded,
                    color: p.warn,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: StatCard(
                    label: l10n.statRoversOnline,
                    value: '${c.overview.roversOnline}',
                    icon: Icons.smart_toy_rounded,
                    color: p.info,
                  ),
                ),
              ],
            ),
            const SizedBox(height: GaiaSpacing.md),
            SizedBox(
              width: double.infinity,
              child: SegmentedButton<AdminTab>(
                showSelectedIcon: false,
                segments: [
                  ButtonSegment(value: AdminTab.requests, label: Text(l10n.adminRequests)),
                  ButtonSegment(value: AdminTab.users, label: Text(l10n.adminUsers)),
                  ButtonSegment(value: AdminTab.rovers, label: Text(l10n.adminRovers)),
                ],
                selected: {c.tab},
                onSelectionChanged: (v) => c.setTab(v.first),
              ),
            ),
            const SizedBox(height: GaiaSpacing.md),
            if (c.error != null)
              Padding(
                padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
                child: InlineError(c.error == 'network' ? l10n.errorNetwork : l10n.errorGeneric),
              ),
            switch (c.tab) {
              AdminTab.requests => const _RequestsList(),
              AdminTab.users => const _UsersList(),
              AdminTab.rovers => const _RoversList(),
            },
          ],
        ),
      ),
    );
  }
}

class _RequestsList extends StatelessWidget {
  const _RequestsList();

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<AdminController>();
    if (c.requests.isEmpty) {
      return SizedBox(
        height: 220,
        child: StateView(icon: Icons.inbox_rounded, title: l10n.adminNoRequests),
      );
    }
    return Column(
      children: [
        for (final r in c.requests)
          Padding(
            padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
            child: _RequestCard(request: r),
          ),
      ],
    );
  }
}

class _RequestCard extends StatelessWidget {
  const _RequestCard({required this.request});
  final AdminRequest request;

  Future<void> _confirmReject(BuildContext context, AdminController c) async {
    final l10n = AppL10n.of(context);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(l10n.reject),
        content: Text(l10n.confirmReject),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(l10n.cancel)),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(100, 46)),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(l10n.reject),
          ),
        ],
      ),
    );
    if (ok == true) await c.reject(request);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final p = context.palette;
    final c = context.read<AdminController>();
    final locale = Localizations.localeOf(context).languageCode;
    final opened = context.select<AdminController, bool>((x) => x.otpOpened.contains(request.id));
    final failed = context.select<AdminController, bool>((x) => x.smsFailedFor == request.id);
    final sent = request.status == RequestStatus.sent || opened;

    return GaiaCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(request.name, style: context.text.titleMedium),
                    Text(request.phone, style: context.text.bodyMedium?.copyWith(color: p.muted)),
                  ],
                ),
              ),
              if (request.createdAt != null)
                Text(
                  formatTime(request.createdAt!, locale),
                  style: context.text.labelSmall?.copyWith(color: p.muted),
                ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              Pill(
                label: request.isReset ? l10n.purposeReset : l10n.purposeSignup,
                color: request.isReset ? p.info : context.scheme.primary,
              ),
              Pill(
                label: l10n.requestStatusLabel(request.status),
                color: request.status == RequestStatus.sent ? p.ok : p.warn,
              ),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                flex: 3,
                child: FilledButton.icon(
                  key: Key('send_otp_${request.id}'),
                  onPressed: () => c.sendOtp(request),
                  icon: Icon(sent ? Icons.refresh_rounded : Icons.sms_rounded),
                  label: Text(sent ? l10n.resendOtp : l10n.sendOtp),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                flex: 2,
                child: OutlinedButton(
                  style: OutlinedButton.styleFrom(
                    foregroundColor: p.bad,
                    minimumSize: const Size.fromHeight(54),
                  ),
                  onPressed: () => _confirmReject(context, c),
                  child: Text(l10n.reject),
                ),
              ),
            ],
          ),
          if (opened || failed)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(
                children: [
                  Icon(
                    failed ? Icons.error_outline_rounded : Icons.check_circle_rounded,
                    size: 18,
                    color: failed ? p.bad : p.ok,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      failed ? l10n.adminSmsFailed : l10n.otpOpenedSms,
                      style: context.text.bodySmall?.copyWith(color: failed ? p.bad : p.ok),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _UsersList extends StatelessWidget {
  const _UsersList();

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<AdminController>();
    final p = context.palette;
    if (c.users.isEmpty) {
      return SizedBox(
        height: 220,
        child: StateView(icon: Icons.people_outline_rounded, title: l10n.adminNoUsers),
      );
    }
    return Column(
      children: [
        for (final u in c.users)
          Padding(
            padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
            child: GaiaCard(
              padding: const EdgeInsets.fromLTRB(16, 12, 8, 12),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(u.name, style: context.text.titleSmall),
                        Text(
                          '@${u.username} · ${u.phone}',
                          style: context.text.bodySmall?.copyWith(color: p.muted),
                        ),
                      ],
                    ),
                  ),
                  Pill(label: u.status, color: u.isActive ? p.ok : p.muted),
                  if (u.isActive)
                    IconButton(
                      tooltip: l10n.disable,
                      onPressed: () async {
                        final ok = await showDialog<bool>(
                          context: context,
                          builder: (ctx) => AlertDialog(
                            title: Text(l10n.disable),
                            content: Text(l10n.confirmDisable),
                            actions: [
                              TextButton(
                                onPressed: () => Navigator.pop(ctx, false),
                                child: Text(l10n.cancel),
                              ),
                              FilledButton(
                                style: FilledButton.styleFrom(minimumSize: const Size(100, 46)),
                                onPressed: () => Navigator.pop(ctx, true),
                                child: Text(l10n.disable),
                              ),
                            ],
                          ),
                        );
                        if (ok == true) await c.disable(u);
                      },
                      icon: Icon(Icons.person_off_rounded, color: p.bad),
                    ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _RoversList extends StatelessWidget {
  const _RoversList();

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = context.watch<AdminController>();
    final p = context.palette;
    final locale = Localizations.localeOf(context).languageCode;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilledButton.icon(
          key: const Key('register_rover'),
          onPressed: () => showRegisterRover(context),
          icon: const Icon(Icons.add_rounded),
          label: Text(l10n.registerRover),
        ),
        const SizedBox(height: GaiaSpacing.sm),
        for (final d in c.devices)
          Padding(
            padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
            child: GaiaCard(
              child: Row(
                children: [
                  Icon(Icons.smart_toy_rounded, color: context.scheme.primary),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(d.name.isEmpty ? d.id : d.name, style: context.text.titleSmall),
                        Text(d.id, style: context.text.bodySmall?.copyWith(color: p.muted)),
                      ],
                    ),
                  ),
                  if (d.lastSeen != null)
                    Text(
                      formatTime(d.lastSeen!, locale),
                      style: context.text.labelSmall?.copyWith(color: p.muted),
                    ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

/// Pick the owner and a name, then show the two keys once, masked behind the reveal pattern.
Future<void> showRegisterRover(BuildContext context) {
  final c = context.read<AdminController>();
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (ctx) => _RegisterRoverSheet(controller: c),
  );
}

class _RegisterRoverSheet extends StatefulWidget {
  const _RegisterRoverSheet({required this.controller});
  final AdminController controller;

  @override
  State<_RegisterRoverSheet> createState() => _RegisterRoverSheetState();
}

class _RegisterRoverSheetState extends State<_RegisterRoverSheet> {
  final _name = TextEditingController(text: 'Rover');
  String? _userId;
  NewDevice? _created;
  bool _busy = false;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _create() async {
    if (_userId == null) return;
    setState(() => _busy = true);
    final d = await widget.controller.registerRover(userId: _userId!, name: _name.text.trim());
    if (mounted) {
      setState(() {
        _busy = false;
        _created = d;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final users = widget.controller.users.where((u) => u.isActive).toList();
    return Padding(
      padding: EdgeInsets.fromLTRB(
        GaiaSpacing.lg,
        0,
        GaiaSpacing.lg,
        GaiaSpacing.lg + MediaQuery.of(context).viewInsets.bottom,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(l10n.registerRover, style: context.text.titleLarge),
          const SizedBox(height: GaiaSpacing.md),
          if (_created == null) ...[
            DropdownButtonFormField<String>(
              key: const Key('rover_owner'),
              initialValue: _userId,
              decoration: InputDecoration(
                labelText: l10n.owner,
                prefixIcon: const Icon(Icons.person_outline_rounded),
              ),
              items: [
                for (final u in users)
                  DropdownMenuItem(value: u.id, child: Text('${u.name} · @${u.username}')),
              ],
              onChanged: (v) => setState(() => _userId = v),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _name,
              decoration: InputDecoration(
                labelText: l10n.roverName,
                prefixIcon: const Icon(Icons.smart_toy_outlined),
              ),
            ),
            const SizedBox(height: GaiaSpacing.md),
            BusyButton(
              label: l10n.registerRover,
              busy: _busy,
              onPressed: _userId == null ? null : _create,
            ),
          ] else ...[
            DetailRow('ID', _created!.deviceId),
            const SizedBox(height: 4),
            SecretRow(label: l10n.deviceKey, value: _created!.deviceKey),
            if (_created!.controlKey.isNotEmpty)
              SecretRow(label: l10n.controlKey, value: _created!.controlKey),
            const SizedBox(height: 8),
            Row(
              children: [
                Icon(Icons.info_outline_rounded, size: 18, color: context.palette.warn),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    l10n.deviceKeyOnce,
                    style: context.text.bodySmall?.copyWith(color: context.palette.warn),
                  ),
                ),
              ],
            ),
            const SizedBox(height: GaiaSpacing.md),
            FilledButton(onPressed: () => Navigator.pop(context), child: Text(l10n.done)),
          ],
        ],
      ),
    );
  }
}
