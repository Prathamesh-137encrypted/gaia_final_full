import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/theme/app_theme.dart';
import '../../core/validators.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../services/api_exceptions.dart';
import '../../services/gaia_api.dart';
import '../../state/onboarding_controller.dart';
import '../../state/session_controller.dart';
import 'auth_widgets.dart';

/// Waiting for approval -> OTP -> username + password, all in one screen.
class OnboardingScreen extends StatelessWidget {
  const OnboardingScreen({super.key, required this.controller});

  final OnboardingController controller;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return ListenableBuilder(
      listenable: controller,
      builder: (context, _) {
        final stage = controller.stage;
        final title = switch (stage) {
          OnboardingStage.waiting => l10n.waitingApprovalTitle,
          OnboardingStage.otp => l10n.enterOtpTitle,
          OnboardingStage.credentials => l10n.setCredentialsTitle,
          _ => l10n.appName,
        };
        return AuthScaffold(
          showBack: stage != OnboardingStage.credentials,
          title: title,
          child: AnimatedSwitcher(
            duration: GaiaMotion.standard,
            child: KeyedSubtree(
              key: ValueKey(stage),
              child: switch (stage) {
                OnboardingStage.waiting => const _WaitingView(),
                OnboardingStage.otp => _OtpView(controller: controller),
                OnboardingStage.credentials => _CredentialsView(controller: controller),
                OnboardingStage.rejected => _EndedView(message: l10n.requestRejected),
                OnboardingStage.expired => _EndedView(message: l10n.requestExpired),
              },
            ),
          ),
        );
      },
    );
  }
}

class _WaitingView extends StatelessWidget {
  const _WaitingView();

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    return AuthCard(
      child: Column(
        children: [
          Icon(Icons.hourglass_top_rounded, size: 44, color: context.scheme.primary),
          const SizedBox(height: GaiaSpacing.md),
          Text(l10n.waitingApprovalBody, textAlign: TextAlign.center),
          const SizedBox(height: GaiaSpacing.lg),
          const ClipRRect(
            borderRadius: BorderRadius.all(Radius.circular(8)),
            child: LinearProgressIndicator(minHeight: 6),
          ),
        ],
      ),
    );
  }
}

class _EndedView extends StatelessWidget {
  const _EndedView({required this.message});
  final String message;

  @override
  Widget build(BuildContext context) {
    return AuthCard(
      child: Column(
        children: [
          StateView(icon: Icons.block_rounded, title: message),
          FilledButton(
            onPressed: () => Navigator.of(context).maybePop(),
            child: Text(AppL10n.of(context).ok),
          ),
        ],
      ),
    );
  }
}

class _OtpView extends StatefulWidget {
  const _OtpView({required this.controller});
  final OnboardingController controller;

  @override
  State<_OtpView> createState() => _OtpViewState();
}

class _OtpViewState extends State<_OtpView> {
  final _otp = TextEditingController();

  @override
  void dispose() {
    _otp.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = widget.controller;
    return AuthCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(l10n.enterOtpBody, textAlign: TextAlign.center),
          const SizedBox(height: GaiaSpacing.md),
          TextField(
            key: const Key('otp'),
            controller: _otp,
            keyboardType: TextInputType.number,
            textAlign: TextAlign.center,
            maxLength: 6,
            autofocus: true,
            style: context.text.headlineMedium?.copyWith(letterSpacing: 10),
            decoration: InputDecoration(labelText: l10n.otpLabel, counterText: ''),
            onSubmitted: (v) => c.submitOtp(v),
          ),
          const SizedBox(height: GaiaSpacing.sm),
          if (c.error != null) InlineError(authErrorText(l10n, c.error!)),
          BusyButton(
            label: l10n.verify,
            busy: c.busy,
            onPressed: () {
              if (_otp.text.trim().length == 6) c.submitOtp(_otp.text);
            },
          ),
        ],
      ),
    );
  }
}

class _CredentialsView extends StatefulWidget {
  const _CredentialsView({required this.controller});
  final OnboardingController controller;

  @override
  State<_CredentialsView> createState() => _CredentialsViewState();
}

class _CredentialsViewState extends State<_CredentialsView> {
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  Timer? _debounce;
  bool? _available;
  bool _checking = false;

  @override
  void dispose() {
    _debounce?.cancel();
    _username.dispose();
    _password.dispose();
    _confirm.dispose();
    super.dispose();
  }

  void _onUsernameChanged(String value) {
    _debounce?.cancel();
    setState(() => _available = null);
    if (!isValidUsername(value)) return;
    _debounce = Timer(const Duration(milliseconds: 400), () async {
      setState(() => _checking = true);
      try {
        final ok = await context.read<GaiaApi>().usernameAvailable(value);
        if (mounted && _username.text == value) setState(() => _available = ok);
      } on ApiException {
        // Availability is re-checked by the server on submit.
      }
      if (mounted) setState(() => _checking = false);
    });
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    if (!widget.controller.isReset && _available == false) return;
    final session = context.read<SessionController>();
    final navigator = Navigator.of(context);
    // Reset ignores the username on the server; a valid placeholder satisfies the schema.
    final username = widget.controller.isReset ? 'reset_user' : _username.text.trim();
    final result = await widget.controller.finish(username: username, password: _password.text);
    if (result == null) return;
    await session.onAuthenticated(result);
    navigator.popUntil((r) => r.isFirst);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final c = widget.controller;
    return AuthCard(
      child: Form(
        key: _form,
        // Errors clear as soon as the user fixes the field (and let the "available" hint show).
        autovalidateMode: AutovalidateMode.onUserInteraction,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (!c.isReset) ...[
              TextFormField(
                key: const Key('username'),
                controller: _username,
                autocorrect: false,
                textInputAction: TextInputAction.next,
                onChanged: _onUsernameChanged,
                decoration: InputDecoration(
                  labelText: l10n.username,
                  prefixIcon: const Icon(Icons.alternate_email_rounded),
                  helperText: _available == true ? l10n.usernameAvailable : null,
                  helperStyle: TextStyle(color: context.palette.ok),
                  errorText: _available == false ? l10n.usernameTaken : null,
                  suffixIcon: _checking
                      ? const Padding(
                          padding: EdgeInsets.all(14),
                          child: SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          ),
                        )
                      : _available == true
                          ? Icon(Icons.check_circle_rounded, color: context.palette.ok)
                          : null,
                ),
                validator: (v) => isValidUsername(v ?? '') ? null : l10n.validationUsernameRule,
              ),
              const SizedBox(height: 14),
            ],
            PasswordField(
              key: const Key('new_password'),
              controller: _password,
              label: l10n.newPassword,
              textInputAction: TextInputAction.next,
              validator: (v) => isValidPassword(v ?? '') ? null : l10n.validationPasswordShort,
            ),
            const SizedBox(height: 14),
            PasswordField(
              key: const Key('confirm_password'),
              controller: _confirm,
              label: l10n.confirmPassword,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _submit(),
              validator: (v) => v == _password.text ? null : l10n.passwordsDontMatch,
            ),
            const SizedBox(height: GaiaSpacing.md),
            if (c.error != null) InlineError(authErrorText(l10n, c.error!)),
            BusyButton(
              label: c.isReset ? l10n.resetPassword : l10n.createAccount,
              busy: c.busy,
              onPressed: _submit,
            ),
          ],
        ),
      ),
    );
  }
}
