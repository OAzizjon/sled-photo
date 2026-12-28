"""Synthetic Windows capture checks. No desktop capture, windows or network."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch
import io

from PIL import Image
import capture


class Capture(TestCase):
    def test_crop_edges_and_direction(self):
        size = (180, 90)
        self.assertEqual(capture._box((179,89), (0,0), size), (0,0,180,90))
        self.assertEqual(capture._box((-4,-8), (181,93), size), (0,0,180,90))
        self.assertEqual(capture._box((80,24), (33,70), size), (33,24,81,71))
        self.assertIsNone(capture._box((33,70), (33,70), size))
        self.assertIsNone(capture._box((10,10), (10,44), size))

    def test_monitor_left_and_above(self):
        origin = (-1920, -360)
        with patch.object(capture.win32api, 'MonitorFromPoint', return_value=1) as lookup, \
             patch.object(capture.win32api, 'GetMonitorInfo',
                          return_value={'Monitor':(-1920,-360,0,720)}), \
             patch.object(capture.ctypes.windll.shcore, 'GetDpiForMonitor') as dpi:
            def scaled(handle, mode, x, y):
                x._obj.value = 144
                return 0
            dpi.side_effect = scaled
            bounds, scale = capture._monitor((100, 90), origin)
            self.assertEqual(lookup.call_args.args[0], (-1820,-270))
            self.assertEqual(bounds, (0,0,1920,1080))
            self.assertEqual(scale, 1.5)

    def test_placement(self):
        bounds = (1920,360,3840,1440)
        for point in ((1920,360),(3839,1439),(3839,360),(1920,1439)):
            x, y = capture._place(point, (450,200), bounds, 15)
            self.assertTrue(1920 <= x <= 3390 and 360 <= y <= 1240)
        self.assertEqual(capture._panel_position((2100,500),(450,200),bounds,15,
                         (2100,500,2340,680))[1], 695)
        self.assertEqual(capture._panel_position((3200,1420),(450,200),bounds,15,
                         (2100,900,3200,1420))[1], 685)

    def test_virtual_window_and_dpi_restore(self):
        with patch.object(capture.tk, 'Tk') as app, patch.object(capture, '_Picker') as picker, \
             patch.object(capture.win32gui, 'GetAncestor', return_value=42), \
             patch.object(capture.win32gui, 'SetWindowPos') as move, \
             patch.object(capture.ctypes.windll.user32, 'SetThreadDpiAwarenessContext',
                          return_value=17) as set_dpi:
            root = app.return_value
            picker.return_value.cancelled = False
            root.winfo_rootx.return_value = -320
            root.winfo_rooty.return_value = -90
            root.winfo_width.return_value = 640
            root.winfo_height.return_value = 270
            root.winfo_pointerxy.return_value = (80, 120)
            screen = Image.new('RGB', (640,270))
            with capture._pixels():
                capture._select(screen, (-320,-90), False, False)
            root.title.assert_called_once_with('След · Выделение экрана')
            self.assertEqual(move.call_args.args[2:6], (-320,-90,640,270))
            set_dpi.assert_called_with(17)
            root.destroy.assert_called_once()
            root.winfo_width.return_value = 320
            with self.assertRaises(RuntimeError), capture._pixels():
                capture._select(screen, (-320,-90), False, False)
            self.assertEqual(root.destroy.call_count, 2)
            self.assertEqual(root.mainloop.call_count, 1)
            set_dpi.assert_called_with(17)

    def test_escape_during_setup_never_enters_mainloop(self):
        with patch.object(capture.tk, 'Tk') as app, patch.object(capture.tk, 'Canvas'), \
             patch.object(capture.ImageTk, 'PhotoImage'), \
             patch.object(capture.win32gui, 'GetAncestor') as ancestor, \
             patch.object(capture.win32gui, 'SetWindowPos') as move:
            root = app.return_value
            def escape():
                keys = {c.args[0]: c.args[1] for c in root.bind.call_args_list}
                keys['<Escape>'](None)
            root.update.side_effect = escape
            self.assertIsNone(capture._select(Image.new('RGB', (90,60)), (0,0), True, True))
            ancestor.assert_not_called()
            move.assert_not_called()
            root.mainloop.assert_not_called()
            root.destroy.assert_called_once()

    def test_idle_cancel_after_activity_and_pending_choice(self):
        with patch.object(capture.tk, 'Canvas'), patch.object(capture.ImageTk, 'PhotoImage'), \
             patch.object(capture, 'monotonic', return_value=0) as clock:
            root = Mock()
            picker = capture._Picker(root, Image.new('RGB', (100,80)), (0,0), True, True)
            keys = {c.args[0]: c.args[1] for c in root.bind.call_args_list}
            picker.box, picker.panel = (0,0,50,20), Mock()
            self.assertEqual(root.after.call_args.args[0], 60_000)
            clock.return_value = 50
            keys['<Motion>'](None)
            clock.return_value = 60
            root.after.call_args.args[1]()
            self.assertEqual(root.after.call_args.args[0], 50_000)
            root.quit.assert_not_called()
            clock.return_value = 110
            root.after.call_args.args[1]()
            self.assertTrue(picker.cancelled)
            self.assertIsNone(picker.box)
            keys['<Return>'](None)
            self.assertIsNone(picker.choice)
            root.quit.assert_called_once()

    def test_escape_and_confirmation_disarm_timer(self):
        with patch.object(capture.tk, 'Canvas'), patch.object(capture.ImageTk, 'PhotoImage'):
            for key in ('<Escape>', '<ButtonPress-3>', '<Return>', '<Control-Return>'):
                root = Mock()
                picker = capture._Picker(root, Image.new('RGB', (100,80)), (0,0), True, True)
                box = (0,0,50,20)
                picker.box, picker.panel = box, Mock()
                keys = {c.args[0]: c.args[1] for c in root.bind.call_args_list}
                keys[key](None)
                root.after_cancel.assert_called_once_with(root.after.return_value)
                root.after.call_args.args[1]()  # A pending timer must not replace a choice.
                expected = (box, key == '<Return>') if 'Return' in key else None
                self.assertEqual(picker.choice, expected)
                root.quit.assert_called_once()

    def test_pick_crop_and_consent(self):
        for online, request in ((True,True), (True,False), (False,False), (False,True)):
            screen = Image.new('RGB', (96,64), 'red')
            box = (13,7,72,58)
            screen.paste('blue', box)
            screen.info['comment'] = b'outside-selection'
            with patch.object(capture, '_pixels', return_value=nullcontext()), \
                 patch.object(capture.win32api, 'GetSystemMetrics', side_effect=[-64,-20]), \
                 patch.object(capture.ImageGrab, 'grab', return_value=screen) as grab, \
                 patch.object(capture, '_select', return_value=(box, request)) as select:
                data, use_online = capture.pick(online, True)
                grab.assert_called_once_with(all_screens=True)
                select.assert_called_once_with(screen, (-64,-20), online, True)
                self.assertEqual(use_online, online and request)
                self.assertNotIn(b'outside-selection', data)
                with Image.open(io.BytesIO(data)) as image:
                    self.assertEqual(image.format, 'JPEG')
                    self.assertEqual(image.size, (59,51))
                    self.assertLess(image.getextrema()[0][1], 5)
                    self.assertGreater(image.getextrema()[2][0], 250)

    def test_cancel_skips_encoding(self):
        with patch.object(capture, '_pixels', return_value=nullcontext()), \
             patch.object(capture.win32api, 'GetSystemMetrics', return_value=0), \
             patch.object(capture.ImageGrab, 'grab', return_value=Image.new('RGB',(40,24))), \
             patch.object(capture, '_select', return_value=None), \
             patch.object(capture, '_encode') as encode:
            self.assertIsNone(capture.pick(True, True))
            encode.assert_not_called()

    def test_notice(self):
        self.assertNotIn('OpenRouter', capture._notice(False, True))
        self.assertNotIn('OpenRouter', capture._notice(True, False))
        self.assertIn('OpenRouter', capture._notice(True, True))
        self.assertIn('Яндекс', capture._notice(True, False))
        self.assertIn('Google Lens', capture._notice(True, False))

    def test_drag_waits_for_click(self):
        with patch.object(capture.tk, 'Canvas') as canvas, \
             patch.object(capture.ImageTk, 'PhotoImage'), \
             patch.object(capture, '_monitor', return_value=((0,0,1400,900), 1)), \
             patch.object(capture.tk, 'Frame') as frame, patch.object(capture.tk, 'Label'), \
             patch.object(capture.tk, 'Button') as btn:
            canvas.return_value.bbox.return_value = (0,0,110,22)
            frame.return_value.winfo_reqwidth.return_value = 380
            frame.return_value.winfo_reqheight.return_value = 190
            for online in (True, False):
                btn.reset_mock()
                root = Mock()
                picker = capture._Picker(root, Image.new('RGB', (1400,900)), (0,0), online, True)
                picker.press(SimpleNamespace(x=400, y=225))
                picker.release(SimpleNamespace(x=82, y=110))
                self.assertIsNone(picker.choice)
                root.quit.assert_not_called()
                actions = {c.kwargs['text']:c.kwargs['command'] for c in btn.call_args_list}
                self.assertEqual('Отследить' in actions, online)
                actions['Проверить локально']()
                self.assertEqual(picker.choice, ((82,110,401,226), False))
                if online:
                    actions['Отследить']()
                    self.assertEqual(picker.choice, ((82,110,401,226), True))
                bindings = {c.args[0]:c.args[1] for c in root.bind.call_args_list}
                for key in ('<Escape>', '<ButtonPress-3>'):
                    bindings[key](None)
                    self.assertIsNone(picker.choice)


if __name__ == '__main__':
    main(verbosity=2)
