using System;
using System.IO;

sealed partial class Wire {
    // One accumulator per message head, including separate quotas for
    // empty members in Connection and Upgrade across repeated fields.
    struct Negotiation {
        int protocols, emptyProtocols, emptyOptions;
        public bool Closing, Nominated, Te;
        public readonly bool Offered => protocols is 1 or 3;
        public readonly bool Selected => protocols==1;

        public void Connection(ReadOnlySpan<char> list) {
            foreach (var range in list.Split(',')) {
                var option=list[range].Trim(" \t");
                if (option.IsEmpty) {
                    if (++emptyOptions>16) throw new InvalidDataException();
                    continue;
                }
                foreach (char c in option) if (!Token(c)) throw new InvalidDataException();
                Te|=option.Equals("te",StringComparison.OrdinalIgnoreCase);
                Nominated|=option.Equals("upgrade",StringComparison.OrdinalIgnoreCase);
                Closing|=option.Equals("close",StringComparison.OrdinalIgnoreCase);
            }
        }

        public void Upgrade(ReadOnlySpan<char> list, string? supported) {
            foreach (var range in list.Split(',')) {
                var item=list[range].Trim(" \t");
                if (item.IsEmpty) {
                    if (++emptyProtocols>16) throw new InvalidDataException();
                    continue;
                }
                int slash=item.IndexOf('/');
                if (slash==0 || slash==item.Length-1) throw new InvalidDataException();
                for (int i=0;i<item.Length;i++)
                    if (i!=slash && !Token(item[i])) throw new InvalidDataException();
                // RFC 9110 §7.8. Compare the protocol name without regard
                // to case and the version exactly, including its separator.
                bool hit = supported != null && slash == supported.IndexOf('/') &&
                    (slash < 0 ? item.Equals(supported, StringComparison.OrdinalIgnoreCase) :
                        item[..slash].Equals(supported.AsSpan(0, slash), StringComparison.OrdinalIgnoreCase) &&
                        item[slash..].SequenceEqual(supported.AsSpan(slash)));
                protocols=UpgradeTable.Step(protocols,hit?1:0);
            }
        }
    }
}
