using System.Collections.Generic;

namespace Ss.Shared
{
    internal static class ReviewRuleList
    {
        // A comma within a PLC array index or quoted name belongs to that symbol.
        internal static IEnumerable<string> Entries(string text)
        {
            int start = 0;
            bool quoted = false;
            bool index = false;
            for (int i = 0; i <= text.Length; i++)
            {
                if (i < text.Length)
                {
                    char c = text[i];
                    if (c == '"') quoted = !quoted;
                    if (!quoted && c == '[') index = true;
                    if (!quoted && c == ']') index = false;
                    if (c != '\r' && c != '\n' && (quoted || index || (c != ',' && c != ';'))) continue;
                }
                string entry = text.Substring(start, i - start).Trim();
                if (entry.Length > 0) yield return entry;
                start = i + 1;
                quoted = index = false;
            }
        }
    }
}
