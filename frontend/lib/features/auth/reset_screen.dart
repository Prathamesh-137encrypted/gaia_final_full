import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/validators.dart';
import '../../l10n/app_localizations.dart';
import '../../services/gaia_api.dart';
import '../../state/onboarding_controller.dart';
import 'auth_widgets.dart';
import 'onboarding_screen.dart';

/// Forgot password: phone number -> the same approval/OTP flow as sign-up.
class ResetScreen extends StatefulWidget {
  const ResetScreen({super.key, this.pollInterval = const Duration(seconds: 3)});

  final Duration pollInterval;

  @override
  State<ResetScreen> createState() => _ResetScreenState();
}

class _ResetScreenState extends State<ResetScreen> {
  final _form = GlobalKey<FormState>();
  final _phone = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _phone.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final controller = OnboardingController(
      api: context.read<GaiaApi>(),
      isReset: true,
      pollInterval: widget.pollInterval,
    );
    final ok = await controller.startReset(normalizePhone(_phone.text));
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
    return AuthScaffold(
      showBack: true,
      title: l10n.resetPassword,
      child: AuthCard(
        child: Form(
          key: _form,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(l10n.resetBody),
              const SizedBox(height: 16),
              TextFormField(
                key: const Key('reset_phone'),
                controller: _phone,
                keyboardType: TextInputType.phone,
                decoration: InputDecoration(
                  labelText: l10n.phone,
                  prefixIcon: const Icon(Icons.phone_outlined),
                ),
                validator: (v) => isValidPhone(v ?? '') ? null : l10n.validationPhone,
              ),
              const SizedBox(height: 16),
              if (_error != null) InlineError(authErrorText(l10n, _error!)),
              BusyButton(label: l10n.sendRequest, busy: _busy, onPressed: _submit),
            ],
          ),
        ),
      ),
    );
  }
}
