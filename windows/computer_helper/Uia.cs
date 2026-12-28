// Reading and pressing the interface of other programs through UI Automation.
// Every call may fail because the program closed or hangs: a read that fails is "not known", and the rules ask the person then.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Threading;
using Interop.UIA;

namespace ShellBotComputer
{
    sealed class Element
    {
        internal string Role = "", Title = "", Value = "";
        internal Rectangle Frame;
        internal int Pid;
        internal bool Password;
        internal IntPtr Window;
        internal IUIAutomationElement Ref;
    }

    static class Uia
    {
        const int P_Rect = 30001, P_Pid = 30002, P_Type = 30003, P_Name = 30005, P_AutomationId = 30011, P_Class = 30012, P_Help = 30013,
            P_Password = 30019, P_Offscreen = 30022, P_Enabled = 30010, P_Focusable = 30009, P_Aria = 30101, P_AriaProps = 30102, P_CanInvoke = 30031, P_CanText = 30040, P_CanValue = 30043, P_Value = 30045, P_ReadOnly = 30046;
        static readonly string[] Types = { "Button", "Calendar", "CheckBox", "ComboBox", "Edit", "Hyperlink", "Image", "ListItem", "List", "Menu", "MenuBar", "MenuItem", "ProgressBar",
            "RadioButton", "ScrollBar", "Slider", "Spinner", "StatusBar", "Tab", "TabItem", "Text", "ToolBar", "ToolTip", "Tree", "TreeItem", "Custom", "Group", "Thumb", "DataGrid", "DataItem",
            "Document", "SplitButton", "Window", "Pane", "Header", "HeaderItem", "Table", "TitleBar", "Separator", "SemanticZoom", "AppBar" };
        static readonly HashSet<string> Actionable = new HashSet<string> { "Button", "CheckBox", "ComboBox", "Edit", "Hyperlink", "ListItem", "MenuItem", "RadioButton", "Slider", "Spinner", "SplitButton", "TabItem", "TreeItem", "DataItem", "HeaderItem" };
        static readonly HashSet<string> MaybeActionable = new HashSet<string> { "Image", "Text", "Custom", "Group", "Pane" };
        static readonly HashSet<string> Holds = new HashSet<string> { "Edit", "ComboBox", "Slider", "Spinner", "Document" };

        static readonly IUIAutomation ui = Make();
        static readonly IUIAutomationCacheRequest one = Cache();
        static readonly IUIAutomationTreeWalker up = ui.ControlViewWalker;

        static IUIAutomation Make()
        {
            var a = new CUIAutomation8();
            var b = a as IUIAutomation2;
            if (b != null) { b.ConnectionTimeout = 1500; b.TransactionTimeout = 1500; }
            return (IUIAutomation)a;
        }
        static IUIAutomationCacheRequest Cache()
        {
            var c = ui.CreateCacheRequest();
            foreach (int p in new[] { P_Rect, P_Pid, P_Type, P_Name, P_AutomationId, P_Class, P_Help, P_Password, P_Offscreen, P_Enabled, P_Focusable, P_Aria, P_AriaProps, P_CanInvoke, P_CanText, P_CanValue, P_Value, P_ReadOnly })
                c.AddProperty(p);
            return c;
        }

        // -- one element's facts, from the cache ----------------------------------------------------------------
        static object Get(IUIAutomationElement e, int p) { try { return e.GetCachedPropertyValue(p); } catch (Exception) { return null; } }
        static string Str(IUIAutomationElement e, int p) { return (Get(e, p) as string) ?? ""; }
        static bool Yes(IUIAutomationElement e, int p) { object v = Get(e, p); return v is bool && (bool)v; }
        static string RoleOf(IUIAutomationElement e)
        { object v = Get(e, P_Type); int i = v is int ? (int)v - 50000 : -1; return i >= 0 && i < Types.Length ? Types[i] : ""; }
        static Rectangle Box(IUIAutomationElement e)
        { try { var r = e.CachedBoundingRectangle; return Rectangle.FromLTRB(r.left, r.top, r.right, r.bottom); } catch (Exception) { return Rectangle.Empty; } }
        static string Name(IUIAutomationElement e)
        { string n = Str(e, P_Name).Trim(); return n.Length > 0 ? n : Str(e, P_Help).Trim(); }
        static bool Editable(IUIAutomationElement e, string role)
        {
            if (role == "Edit") return !(Yes(e, P_CanValue) && Yes(e, P_ReadOnly));
            if (role != "Document") return false;
            // a page is a document that is only read; an editor (Notepad, WordPad, Word) says it can be written to, or takes the caret
            return Yes(e, P_CanValue) ? !Yes(e, P_ReadOnly) : Yes(e, P_CanText) && Yes(e, P_Focusable) && Str(e, P_Class).IndexOf("Rich", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        // -- lists ----------------------------------------------------------------------------------------------
        /// The elements a person could act on in these windows, breadth first, within `display`.
        internal static List<Element> List(IEnumerable<IntPtr> windows, Rectangle display, int limit, int ms)
        {
            var found = new List<Element>();
            var clock = Stopwatch.StartNew();
            var all = ui.ControlViewCondition;
            foreach (IntPtr w in windows)
            {
                var queue = new Queue<KeyValuePair<IUIAutomationElement, int>>();
                try { queue.Enqueue(new KeyValuePair<IUIAutomationElement, int>(ui.ElementFromHandleBuildCache(w, one), 0)); } catch (Exception) { continue; }
                int visited = 0;
                while (queue.Count > 0 && found.Count < limit && visited < 2000 && clock.ElapsedMilliseconds < ms)
                {
                    var q = queue.Dequeue();
                    visited++;
                    if (q.Value > 0) Consider(q.Key, w, display, found);
                    if (q.Value > 40) continue;
                    try
                    {
                        var kids = q.Key.FindAllBuildCache(TreeScope.TreeScope_Children, all, one);
                        int n = Math.Min(kids == null ? 0 : kids.Length, 250);
                        for (int i = 0; i < n; i++) queue.Enqueue(new KeyValuePair<IUIAutomationElement, int>(kids.GetElement(i), q.Value + 1));
                    }
                    catch (Exception) { }
                }
            }
            return found;
        }

        static void Consider(IUIAutomationElement e, IntPtr window, Rectangle display, List<Element> found)
        {
            string role = RoleOf(e), name = Name(e);
            bool editable = Editable(e, role);
            if (!(Actionable.Contains(role) || (role == "Document" && editable) || (MaybeActionable.Contains(role) && name.Length > 0 && Yes(e, P_CanInvoke)))) return;
            if (Yes(e, P_Offscreen)) return;
            Rectangle box = Box(e);
            if (box.Width < 2 || box.Height < 2 || !display.IntersectsWith(box)) return;
            if (role == "MenuItem" && name.Length == 0) return;
            bool secret = Yes(e, P_Password);
            found.Add(new Element
            {
                Role = role, Title = Rules.Clip(name, 80), Frame = box, Pid = PidOf(e), Window = window, Ref = e, Password = secret,
                Value = secret || !Holds.Contains(role) ? "" : Rules.Clip(Str(e, P_Value), 80)
            });
        }
        static int PidOf(IUIAutomationElement e) { object v = Get(e, P_Pid); return v is int ? (int)v : 0; }

        // -- one element, for the rules ----------------------------------------------------------------------------
        static List<IUIAutomationElement> Climb(IUIAutomationElement e)
        {
            var chain = new List<IUIAutomationElement>();
            while (e != null && chain.Count < 10)
            {
                chain.Add(e);
                string r = RoleOf(e);
                if (r == "Document" || r == "Window" || r == "TitleBar") break;
                try { e = up.GetParentElementBuildCache(e, one); } catch (Exception) { break; }
            }
            return chain;
        }

        /// What a click on this element presses: itself, or the control it is part of.
        static Hit Describe(IUIAutomationElement e, bool climb)
        {
            var chain = climb ? Climb(e) : new List<IUIAutomationElement> { e };
            int at = chain.FindIndex(x => { string r = RoleOf(x); return Rules.Pressable.Contains(r) || r == "Edit" || r == "ComboBox"; });
            var own = chain[Math.Max(at, 0)];
            string role = RoleOf(own), title = Name(own);
            var h = new Hit { Role = role, Pid = PidOf(own), Password = Yes(own, P_Password), Editable = Editable(own, role) };
            string aria = Str(own, P_AriaProps).Replace(" ", "");
            h.Search = Str(own, P_Aria) == "searchbox";
            h.Multiline = aria.Contains("multiline=true");
            if (!h.Password && Holds.Contains(role)) h.ValueHead = Rules.Clip(Str(own, P_Value), 64);
            if (title.Length == 0 && at > 0) title = Name(chain[0]).Length <= 40 ? Name(chain[0]) : "";
            h.Title = Rules.Clip(title, 120);
            if (at > 0 && !h.TextEntry) h.Inner = chain.Take(at).Select(x => Rules.Clip(Name(x), 120)).Where(n => n.Length > 0 && n != h.Title).Distinct().ToList();
            h.CloseButton = role == "Button" && Str(own, P_AutomationId) == "Close" && chain.Any(x => RoleOf(x) == "TitleBar");
            return h;
        }

        internal static Hit At(Point p)
        {
            try { return Describe(ui.ElementFromPointBuildCache(new tagPOINT { x = p.X, y = p.Y }, one), true); } catch (Exception) { return null; }
        }

        internal static Hit Focused()
        {
            try { return Describe(ui.GetFocusedElementBuildCache(one), false); } catch (Exception) { return null; }
        }

        /// The listed element read again now; null when it is gone.
        internal static Hit Reread(Element e, bool climb = false)
        {
            try { return Describe(e.Ref.BuildUpdatedCache(one), climb); } catch (Exception) { return null; }
        }
        internal static Rectangle? BoxNow(Element e)
        { try { var r = e.Ref.CurrentBoundingRectangle; return Rectangle.FromLTRB(r.left, r.top, r.right, r.bottom); } catch (Exception) { return null; } }

        /// The address of the page around a point, an element or the focus; "" when it cannot be read.
        internal static string PageAddress(Point? p, Element e)
        {
            try
            {
                var x = e != null ? e.Ref.BuildUpdatedCache(one) : p.HasValue ? ui.ElementFromPointBuildCache(new tagPOINT { x = p.Value.X, y = p.Value.Y }, one) : ui.GetFocusedElementBuildCache(one);
                for (int i = 0; i < 40 && x != null; i++)
                {
                    if (RoleOf(x) == "Document") { string v = Str(x, P_Value); if (v.Length > 0) return v; }
                    x = up.GetParentElementBuildCache(x, one);
                }
            }
            catch (Exception) { }
            return "";
        }

        /// The focused field's text, for a comparison only: never logged, never sent. Null: no text field, or not readable.
        internal static string FocusedText(out bool secret)
        {
            secret = false;
            try
            {
                var e = ui.GetFocusedElementBuildCache(one);
                secret = Yes(e, P_Password);
                if (secret) return null;
                return TextOf(e);
            }
            catch (Exception) { return null; }
        }
        static string TextOf(IUIAutomationElement e)
        {
            var v = e.GetCurrentPattern(10002) as IUIAutomationValuePattern;
            if (v != null) return v.CurrentValue ?? "";
            var t = e.GetCurrentPattern(10014) as IUIAutomationTextPattern;
            return t == null ? null : t.DocumentRange.GetText(200000);
        }

        // -- acting --------------------------------------------------------------------------------------------------
        /// Runs `a` with a limit: a press that opens a window may not come back before that window closes.
        static string Bounded(Func<string> a, int ms)
        {
            string answer = null;
            var t = new Thread(() => { try { answer = a(); } catch (Exception) { answer = "failed"; } }) { IsBackground = true };
            t.SetApartmentState(ApartmentState.MTA);
            t.Start();
            return t.Join(ms) ? answer : null;
        }

        /// Null: pressed.
        /// `behind`: a background session. UI Automation activates the window of a classic Windows button before it presses it (measured),
        /// so there the button gets its own click message, and nothing is given the focus.
        internal static string Press(Element e, bool behind)
        {
            return Bounded(() =>
            {
                if (behind && (e.Role == "Button" || e.Role == "CheckBox" || e.Role == "RadioButton"))
                {
                    IntPtr h = e.Ref.CurrentNativeWindowHandle;
                    if (h != IntPtr.Zero && Native.ClassOf(h).IndexOf("BUTTON", StringComparison.OrdinalIgnoreCase) >= 0) return Native.PostMessage(h, 0x00F5, IntPtr.Zero, IntPtr.Zero) ? null : "failed";     // BM_CLICK
                }
                var invoke = e.Ref.GetCurrentPattern(10000) as IUIAutomationInvokePattern;
                if (invoke != null) { invoke.Invoke(); return null; }
                var toggle = e.Ref.GetCurrentPattern(10015) as IUIAutomationTogglePattern;
                if (toggle != null) { toggle.Toggle(); return null; }
                var select = e.Ref.GetCurrentPattern(10010) as IUIAutomationSelectionItemPattern;
                if (select != null) { select.Select(); return null; }
                var expand = e.Ref.GetCurrentPattern(10005) as IUIAutomationExpandCollapsePattern;
                if (expand != null)
                {
                    if (expand.CurrentExpandCollapseState == ExpandCollapseState.ExpandCollapseState_Expanded) expand.Collapse(); else expand.Expand();
                    return null;
                }
                var old = e.Ref.GetCurrentPattern(10018) as IUIAutomationLegacyIAccessiblePattern;
                if (old != null && !string.IsNullOrEmpty(old.CurrentDefaultAction)) { old.DoDefaultAction(); return null; }
                if (!behind && (e.Role == "Edit" || e.Role == "Document" || e.Role == "ComboBox")) { e.Ref.SetFocus(); return null; }
                return "failed";
            }, 3000);
        }

        /// Null: set. `typed`: whether the field reads back as the text.
        internal static string SetText(Element e, string text, bool behind, out string typed)
        {
            string after = null;
            bool secret = e.Password;
            string err = Bounded(() =>
            {
                var v = e.Ref.GetCurrentPattern(10002) as IUIAutomationValuePattern;
                if (v == null || v.CurrentIsReadOnly != 0) return "failed";
                IntPtr h = behind ? e.Ref.CurrentNativeWindowHandle : IntPtr.Zero;
                IntPtr r;
                // a classic text field in the background: its own messages (select all, replace), because SetValue activates its window
                if (h != IntPtr.Zero && Native.ClassOf(h).IndexOf("EDIT", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    if (Native.SendMessageTimeout(h, 0x00B1, IntPtr.Zero, new IntPtr(-1), 2, 1000, out r) == IntPtr.Zero) return "failed";
                    if (Native.SendMessageTimeout(h, 0x00C2, new IntPtr(1), text.Replace("\r\n", "\n").Replace("\n", "\r\n"), 2, 2000, out r) == IntPtr.Zero) return "failed";
                }
                else v.SetValue(text);
                Thread.Sleep(60);
                if (!secret) try { after = v.CurrentValue; } catch (Exception) { }
                return null;
            }, 4000);
            typed = !secret && after != null && Plain(after) == Plain(text) ? "in_field" : "unsure";
            return err;
        }
        internal static string Plain(string s) { return new string((s ?? "").Where(c => !char.IsWhiteSpace(c) && c != 0x200B).ToArray()); }
    }
}
