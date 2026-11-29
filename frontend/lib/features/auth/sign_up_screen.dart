import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/validators.dart';
import '../../l10n/app_localizations.dart';
import '../../services/gaia_api.dart';
import '../../state/app_settings.dart';
import '../../state/onboarding_controller.dart';
import 'auth_widgets.dart';
import 'onboarding_screen.dart';

/// Name, phone and language. The language applies live so the rest of the flow is in it.
class SignUpScreen extends StatefulWidget {
  const SignUpScreen({super.key, this.pollInterval = const Duration(seconds: 3)});

  final Duration pollInterval;

  @override
  State<SignUpScreen> createState() => _SignUpScreenState();
}

class _SignUpScreenState extends State<SignUpScreen> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _phone = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final settings = context.read<AppSettings>();
    final controller = OnboardingController(
      api: context.read<GaiaApi>(),
      pollInterval: widget.pollInterval,
    );
    final ok = await controller.startSignup(
      name: _name.text.trim(),
      phone: normalizePhone(_phone.text),
      language: settings.locale,
    );
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = ok ? null : (controller.error ?? 'generic');
    });
    if (ok) {
      await Navigator.of(context).push(MaterialPageRoute<void>(
        builder: (_) => OnboardingScreen(controller: controller),
      ));
    }
    controller.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final settings = context.watch<AppSettings>();
    return AuthScaffold(
      showBack: true,
      title: l10n.signUp,
      child: AuthCard(
        child: Form(
          key: _form,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextFormField(
                key: const Key('name'),
                controller: _name,
                textCapitalization: TextCapitalization.words,
                textInputAction: TextInputAction.next,
                decoration: InputDecoration(
                  labelText: l10n.fullName,
                  prefixIcon: const Icon(Icons.badge_outlined),
                ),
                validator: (v) => (v == null || v.trim().length < 2) ? l10n.validationRequired : null,
              ),
              const SizedBox(height: 14),
              TextFormField(
                key: const Key('phone'),
                controller: _phone,
                keyboardType: TextInputType.phone,
                textInputAction: TextInputAction.done,
                decoration: InputDecoration(
                  labelText: l10n.phone,
                  prefixIcon: const Icon(Icons.phone_outlined),
                  hintText: '+91 98765 43210',
                ),
                validator: (v) => isValidPhone(v ?? '') ? null : l10n.validationPhone,
              ),
              const SizedBox(height: 18),
              Text(l10n.chooseLanguage, style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 10),
              LanguagePicker(value: settings.locale, onChanged: settings.setLocale),
              const SizedBox(height: 18),
              if (_error != null) InlineError(authErrorText(l10n, _error!)),
              BusyButton(label: l10n.createAccount, busy: _busy, onPressed: _submit),
              TextButton(
                onPressed: () => Navigator.of(context).maybePop(),
                child: Text(l10n.haveAccount),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
