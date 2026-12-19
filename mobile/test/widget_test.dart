import 'package:flutter_test/flutter_test.dart';
import 'package:edgegate_anpr/main.dart';

void main() {
  testWidgets('EdgeGateApp smoke test', (WidgetTester tester) async {
    await tester.pumpWidget(const EdgeGateApp());
  });
}
