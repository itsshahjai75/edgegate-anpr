import 'dart:async';
import 'dart:ui';
import 'package:flutter/material.dart';

enum ResidentToastType { pending, success, error, info }

class ResidentToast {
  static final GlobalKey<NavigatorState> navigatorKey = GlobalKey<NavigatorState>();
  static OverlayEntry? _entry;
  static Timer? _timer;

  static void show(
    String title, {
    String? subtitle,
    ResidentToastType type = ResidentToastType.info,
    Duration? duration,
  }) {
    final overlay = navigatorKey.currentState?.overlay;
    if (overlay == null) return;

    _timer?.cancel();
    _entry?.remove();
    _entry = null;

    final Color bg;
    final Color border;
    final Widget icon;
    switch (type) {
      case ResidentToastType.pending:
        bg = const Color(0xCC0F172A);
        border = const Color(0x9938BDF8);
        icon = const SizedBox(
          width: 18,
          height: 18,
          child: CircularProgressIndicator(strokeWidth: 2, color: Color(0xFF38BDF8)),
        );
        break;
      case ResidentToastType.success:
        bg = const Color(0xCC064E3B);
        border = const Color(0xAA10B981);
        icon = const Icon(Icons.check_circle, color: Color(0xFF34D399), size: 20);
        break;
      case ResidentToastType.error:
        bg = const Color(0xD67F1D1D);
        border = const Color(0xBBF43F5E);
        icon = const Icon(Icons.error_outline, color: Color(0xFFFCA5A5), size: 20);
        break;
      case ResidentToastType.info:
        bg = const Color(0xCC0F172A);
        border = const Color(0x9964748B);
        icon = const Icon(Icons.info_outline, color: Color(0xFF38BDF8), size: 20);
        break;
    }

    _entry = OverlayEntry(
      builder: (ctx) {
        final topPad = MediaQuery.of(ctx).padding.top + 12;
        return Positioned(
          top: topPad,
          left: 16,
          right: 16,
          child: Material(
            color: Colors.transparent,
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 440),
                child: GestureDetector(
                  onTap: dismiss,
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(14),
                    child: BackdropFilter(
                      filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
                        decoration: BoxDecoration(
                          color: bg,
                          borderRadius: BorderRadius.circular(14),
                          border: Border.all(color: border, width: 1.1),
                          boxShadow: const [
                            BoxShadow(color: Colors.black45, blurRadius: 16, offset: Offset(0, 6)),
                          ],
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            icon,
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    title,
                                    style: const TextStyle(
                                      color: Colors.white,
                                      fontSize: 13,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                  if (subtitle != null && subtitle.trim().isNotEmpty)
                                    Padding(
                                      padding: const EdgeInsets.only(top: 2),
                                      child: Text(
                                        subtitle.trim(),
                                        maxLines: 3,
                                        overflow: TextOverflow.ellipsis,
                                        style: const TextStyle(
                                          color: Color(0xFFE2E8F0),
                                          fontSize: 11.5,
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ),
                            const SizedBox(width: 6),
                            const Icon(Icons.close, color: Colors.white70, size: 16),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );

    overlay.insert(_entry!);
    _timer = Timer(
      duration ??
          (type == ResidentToastType.pending
              ? const Duration(seconds: 30)
              : (type == ResidentToastType.error
                  ? const Duration(milliseconds: 8000)
                  : const Duration(milliseconds: 3500))),
      dismiss,
    );
  }

  static void dismiss() {
    _timer?.cancel();
    _timer = null;
    _entry?.remove();
    _entry = null;
  }

  static Future<T> track<T>(
    String pendingTitle,
    String successTitle,
    Future<T> Function() task,
  ) async {
    show(pendingTitle, type: ResidentToastType.pending);
    try {
      final res = await task();
      show(successTitle, type: ResidentToastType.success);
      return res;
    } catch (e) {
      show(
        'Action failed',
        subtitle: e.toString().replaceFirst('Exception: ', ''),
        type: ResidentToastType.error,
      );
      rethrow;
    }
  }
}
