// The text in a frame, read by Windows' own on-device recogniser (the languages the person installed). Nothing leaves the PC.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using Windows.Foundation;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

namespace ShellBotComputer
{
    static class Ocr
    {
        /// Lines with their place on the screen. Empty: nothing found, or no language installed.
        internal static List<KeyValuePair<string, Rectangle>> Read(Frame f)
        {
            var found = new List<KeyValuePair<string, Rectangle>>();
            try
            {
                var engine = OcrEngine.TryCreateFromUserProfileLanguages();
                if (engine == null) { var any = OcrEngine.AvailableRecognizerLanguages.FirstOrDefault(); if (any != null) engine = OcrEngine.TryCreateFromLanguage(any); }
                if (engine == null) return found;
                using (var copy = new Bitmap(f.Display.Width, f.Display.Height, PixelFormat.Format32bppArgb))
                {
                    using (var g = Graphics.FromImage(copy)) g.DrawImage(f.Image, new Rectangle(0, 0, copy.Width, copy.Height));
                    var bits = copy.LockBits(new Rectangle(0, 0, copy.Width, copy.Height), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
                    var raw = new byte[bits.Stride * copy.Height];
                    Marshal.Copy(bits.Scan0, raw, 0, raw.Length);
                    copy.UnlockBits(bits);
                    var soft = new SoftwareBitmap(BitmapPixelFormat.Bgra8, copy.Width, copy.Height, BitmapAlphaMode.Premultiplied);
                    var w1 = new DataWriter(); w1.WriteBytes(raw);
                    soft.CopyFromBuffer(w1.DetachBuffer());
                    var job = engine.RecognizeAsync(soft);
                    for (int i = 0; i < 400 && job.Status == AsyncStatus.Started; i++) Thread.Sleep(10);
                    if (job.Status != AsyncStatus.Completed) return found;
                    foreach (var line in job.GetResults().Lines)
                    {
                        double l = line.Words.Min(w => w.BoundingRect.Left), t = line.Words.Min(w => w.BoundingRect.Top), r = line.Words.Max(w => w.BoundingRect.Right), b = line.Words.Max(w => w.BoundingRect.Bottom);
                        found.Add(new KeyValuePair<string, Rectangle>(Join(line.Words.Select(w => w.Text)), new Rectangle(f.Display.Left + (int)l, f.Display.Top + (int)t, (int)(r - l), (int)(b - t))));
                    }
                }
            }
            catch (Exception e) { Program.Note(e); }
            return found;
        }

        /// The recogniser gives Chinese and Japanese one character a word: only words with Latin letters or digits get a blank between them.
        static string Join(IEnumerable<string> words)
        {
            string s = "";
            foreach (var w in words) s += s.Length > 0 && s[s.Length - 1] < 0x2E80 && w.Length > 0 && w[0] < 0x2E80 ? " " + w : w;
            return s;
        }
    }
}
