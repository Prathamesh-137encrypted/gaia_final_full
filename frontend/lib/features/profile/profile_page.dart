import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/theme/app_theme.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../services/api_exceptions.dart';
import '../../state/app_settings.dart';
import '../../state/session_controller.dart';
import '../auth/auth_widgets.dart';

/// Name, username, phone, language, theme, farm details and log out.
class ProfilePage extends StatefulWidget {
  const ProfilePage({super.key});

  @override
  State<ProfilePage> createState() => _ProfilePageState();
}

class _ProfilePageState extends State<ProfilePage> {
  late final TextEditingController _farm;
  late final TextEditingController _state;
  late final TextEditingController _district;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    final f = context.read<SessionController>().farm;
    _farm = TextEditingController(text: f.name);
    _state = TextEditingController(text: f.state ?? '');
    _district = TextEditingController(text: f.district ?? '');
  }

  @override
  void dispose() {
    _farm.dispose();
    _state.dispose();
    _district.dispose();
    super.dispose();
  }

  Future<void> _saveFarm() async {
    final l10n = AppL10n.of(context);
    final session = context.read<SessionController>();
    setState(() => _saving = true);
    try {
      await session.saveFarm(
        name: _farm.text.trim(),
        state: _state.text.trim(),
        district: _district.text.trim(),
      );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(l10n.saved)));
      }
    } on ApiException catch (e) {
      if (mounted) showError(context, e.isNetwork ? l10n.errorNetwork : l10n.errorGeneric);
    }
    if (mounted) setState(() => _saving = false);
  }

  Future<void> _logout() async {
    final l10n = AppL10n.of(context);
    final session = context.read<SessionController>();
    final navigator = Navigator.of(context);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(l10n.logout),
        content: Text(l10n.confirmLogout),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(l10n.cancel)),
          FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(100, 46)),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(l10n.logout),
          ),
        ],
      ),
    );
    if (ok != true) return;
    await session.signOut();
    navigator.popUntil((r) => r.isFirst);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final session = context.watch<SessionController>();
    final settings = context.watch<AppSettings>();
    final user = session.user;
    final p = context.palette;
    final initial = (user?.name.isNotEmpty ?? false) ? user!.name.characters.first : '?';

    return Scaffold(
      appBar: AppBar(title: Text(l10n.profileTitle)),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(
          GaiaSpacing.md,
          GaiaSpacing.xs,
          GaiaSpacing.md,
          GaiaSpacing.xl,
        ),
        children: [
          GaiaCard(
            child: Row(
              children: [
                CircleAvatar(
                  radius: 32,
                  backgroundColor: context.scheme.primary,
                  child: Text(
                    initial.toUpperCase(),
                    style: TextStyle(
                      fontSize: 28,
                      fontWeight: FontWeight.w800,
                      color: context.scheme.onPrimary,
                    ),
                  ),
                ),
                const SizedBox(width: GaiaSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(user?.name ?? '', style: context.text.titleLarge),
                      Text('@${user?.username ?? ''}',
                          style: context.text.bodyMedium?.copyWith(color: context.scheme.primary)),
                      Text(user?.phone ?? '',
                          style: context.text.bodySmall?.copyWith(color: p.muted)),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: GaiaSpacing.md),
          GaiaCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(l10n.language, style: context.text.titleSmall),
                const SizedBox(height: 10),
                LanguagePicker(value: settings.locale, onChanged: session.setLanguage),
                const SizedBox(height: GaiaSpacing.md),
                Text(l10n.theme, style: context.text.titleSmall),
                const SizedBox(height: 10),
                SizedBox(
                  width: double.infinity,
                  child: SegmentedButton<String>(
                    showSelectedIcon: false,
                    segments: [
                      ButtonSegment(
                        value: 'system',
                        icon: const Icon(Icons.brightness_auto_rounded),
                        label: Text(l10n.themeSystem),
                      ),
                      ButtonSegment(
                        value: 'light',
                        icon: const Icon(Icons.light_mode_rounded),
                        label: Text(l10n.themeLight),
                      ),
                      ButtonSegment(
                        value: 'dark',
                        icon: const Icon(Icons.dark_mode_rounded),
                        label: Text(l10n.themeDark),
                      ),
                    ],
                    selected: {settings.themeName},
                    onSelectionChanged: (v) => session.setTheme(v.first),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: GaiaSpacing.md),
          GaiaCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(l10n.farm, style: context.text.titleSmall),
                const SizedBox(height: 10),
                TextField(
                  controller: _farm,
                  decoration: InputDecoration(
                    labelText: l10n.farmName,
                    prefixIcon: const Icon(Icons.agriculture_rounded),
                  ),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _state,
                        decoration: InputDecoration(labelText: l10n.farmState),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: _district,
                        decoration: InputDecoration(labelText: l10n.farmDistrict),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 14),
                BusyButton(label: l10n.save, busy: _saving, onPressed: _saveFarm),
              ],
            ),
          ),
          const SizedBox(height: GaiaSpacing.lg),
          OutlinedButton.icon(
            onPressed: _logout,
            style: OutlinedButton.styleFrom(foregroundColor: p.bad),
            icon: const Icon(Icons.logout_rounded),
            label: Text(l10n.logout),
          ),
        ],
      ),
    );
  }
}
