import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/theme/app_theme.dart';
import '../../core/widgets/gaia_widgets.dart';
import '../../l10n/app_localizations.dart';
import '../../models/account.dart';
import '../../state/app_settings.dart';

/// Brand header + scrolling body used by every pre-login screen.
class AuthScaffold extends StatelessWidget {
  const AuthScaffold({
    super.key,
    required this.child,
    this.title,
    this.showTools = false,
    this.showBack = false,
  });

  final Widget child;
  final String? title;

  /// Language and server-address buttons (sign-in only).
  final bool showTools;
  final bool showBack;

  @override
  Widget build(BuildContext context) {
    final l10n = AppL10n.of(context);
    final scheme = context.scheme;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(GaiaSpacing.lg),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 460),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      if (showBack)
                        IconButton(
                          onPressed: () => Navigator.of(context).maybePop(),
                          icon: const Icon(Icons.arrow_back_rounded),
                        ),
                      const Spacer(),
                      if (showTools) ...[
                        IconButton(
                          tooltip: l10n.language,
                          onPressed: () => showLanguageSheet(context),
                          icon: const Icon(Icons.translate_rounded),
                        ),
                        IconButton(
                          tooltip: l10n.settings,
                          onPressed: () => showServerSheet(context),
                          icon: const Icon(Icons.tune_rounded),
                        ),
                      ],
                    ],
                  ),
                  const SizedBox(height: GaiaSpacing.sm),
                  Center(
                    child: Container(
                      width: 84,
                      height: 84,
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                          colors: [scheme.primary, scheme.primary.withValues(alpha: 0.7)],
                        ),
                        borderRadius: BorderRadius.circular(28),
                        boxShadow: [
                          BoxShadow(
                            color: scheme.primary.withValues(alpha: 0.30),
                            blurRadius: 24,
                            offset: const Offset(0, 10),
                          ),
                        ],
                      ),
                      child: Icon(Icons.eco_rounded, size: 46, color: scheme.onPrimary),
                    ),
                  ),
                  const SizedBox(height: GaiaSpacing.md),
                  Text(
                    l10n.appName,
                    textAlign: TextAlign.center,
                    style: context.text.headlineMedium?.copyWith(
                      fontWeight: FontWeight.w900,
                      letterSpacing: 2,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    title ?? l10n.tagline,
                    textAlign: TextAlign.center,
                    style: context.text.bodyLarge?.copyWith(color: context.palette.muted),
                  ),
                  const SizedBox(height: GaiaSpacing.lg),
                  child,
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Five language chips with native names; applies live through [AppSettings].
class LanguagePicker extends StatelessWidget {
  const LanguagePicker({super.key, required this.value, required this.onChanged});

  final String value;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final code in supportedLanguages)
          ChoiceChip(
            label: Text(languageNativeNames[code]!),
            selected: value == code,
            showCheckmark: false,
            labelStyle: TextStyle(
              fontWeight: FontWeight.w700,
              color: value == code ? context.scheme.onPrimary : null,
            ),
            selectedColor: context.scheme.primary,
            onSelected: (_) => onChanged(code),
          ),
      ],
    );
  }
}

Future<void> showLanguageSheet(BuildContext context) {
  final settings = context.read<AppSettings>();
  return showModalBottomSheet<void>(
    context: context,
    builder: (ctx) => Padding(
      padding: const EdgeInsets.fromLTRB(GaiaSpacing.lg, 0, GaiaSpacing.lg, GaiaSpacing.xl),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(AppL10n.of(ctx).chooseLanguage, style: Theme.of(ctx).textTheme.titleLarge),
          const SizedBox(height: GaiaSpacing.md),
          ListenableBuilder(
            listenable: settings,
            builder: (_, __) => LanguagePicker(
              value: settings.locale,
              onChanged: (c) {
                settings.setLocale(c);
                Navigator.of(ctx).pop();
              },
            ),
          ),
        ],
      ),
    ),
  );
}

/// Small sheet to point the app at the backend (e.g. http://192.168.1.10:8000).
Future<void> showServerSheet(BuildContext context) {
  final settings = context.read<AppSettings>();
  final controller = TextEditingController(text: settings.baseUrl);
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (ctx) => Padding(
      padding: EdgeInsets.fromLTRB(
        GaiaSpacing.lg,
        0,
        GaiaSpacing.lg,
        GaiaSpacing.lg + MediaQuery.of(ctx).viewInsets.bottom,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(AppL10n.of(ctx).serverUrl, style: Theme.of(ctx).textTheme.titleLarge),
          const SizedBox(height: GaiaSpacing.md),
          TextField(
            controller: controller,
            keyboardType: TextInputType.url,
            autocorrect: false,
            decoration: InputDecoration(hintText: AppL10n.of(ctx).serverUrlHint),
          ),
          const SizedBox(height: GaiaSpacing.md),
          FilledButton(
            onPressed: () {
              settings.setBaseUrl(controller.text);
              Navigator.of(ctx).pop();
            },
            child: Text(AppL10n.of(ctx).save),
          ),
        ],
      ),
    ),
  );
}

/// Password field with a show/hide toggle.
class PasswordField extends StatefulWidget {
  const PasswordField({
    super.key,
    required this.controller,
    required this.label,
    this.validator,
    this.textInputAction,
    this.onSubmitted,
    this.autofillHints,
  });

  final TextEditingController controller;
  final String label;
  final FormFieldValidator<String>? validator;
  final TextInputAction? textInputAction;
  final ValueChanged<String>? onSubmitted;
  final Iterable<String>? autofillHints;

  @override
  State<PasswordField> createState() => _PasswordFieldState();
}

class _PasswordFieldState extends State<PasswordField> {
  bool _hidden = true;

  @override
  Widget build(BuildContext context) {
    return TextFormField(
      controller: widget.controller,
      obscureText: _hidden,
      validator: widget.validator,
      textInputAction: widget.textInputAction,
      onFieldSubmitted: widget.onSubmitted,
      autofillHints: widget.autofillHints,
      decoration: InputDecoration(
        labelText: widget.label,
        prefixIcon: const Icon(Icons.lock_outline_rounded),
        suffixIcon: IconButton(
          onPressed: () => setState(() => _hidden = !_hidden),
          icon: Icon(_hidden ? Icons.visibility_rounded : Icons.visibility_off_rounded),
        ),
      ),
    );
  }
}

/// Inline red error line under a form.
class InlineError extends StatelessWidget {
  const InlineError(this.message, {super.key});
  final String message;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: GaiaSpacing.sm),
      child: Row(
        children: [
          Icon(Icons.error_outline_rounded, size: 18, color: context.palette.bad),
          const SizedBox(width: 8),
          Expanded(
            child: Text(message, style: TextStyle(color: context.palette.bad)),
          ),
        ],
      ),
    );
  }
}

/// Filled button that shows a spinner while [busy].
class BusyButton extends StatelessWidget {
  const BusyButton({super.key, required this.label, required this.onPressed, this.busy = false});

  final String label;
  final VoidCallback? onPressed;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    return FilledButton(
      onPressed: busy ? null : onPressed,
      child: busy
          ? const SizedBox(
              width: 22,
              height: 22,
              child: CircularProgressIndicator(strokeWidth: 2.4),
            )
          : Text(label),
    );
  }
}

/// Maps a controller error key to localized text.
String authErrorText(AppL10n l10n, String key) => switch (key) {
      'network' => l10n.errorNetwork,
      'otpWrong' => l10n.otpWrong,
      'taken' => l10n.usernameTaken,
      'invalid' => l10n.invalidCredentials,
      _ => l10n.errorGeneric,
    };

/// Wraps content in a card with the standard padding.
class AuthCard extends StatelessWidget {
  const AuthCard({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) =>
      GaiaCard(padding: const EdgeInsets.all(GaiaSpacing.lg), child: child);
}
