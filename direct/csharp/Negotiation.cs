using System;
using System.IO;

sealed partial class Wire {
    // One accumulator per message head, including separate quotas for
    // empty members in Connection and Upgrade across repeated fields.
    struct Negotiation {
        int protocols, emptyProtocols, emptyOptions;
        public bool Closing, Nominated, Te, LocalTrace;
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
                LocalTrace|=option.Equals("x-trace",StringComparison.OrdinalIgnoreCase);
                Nominated|=option.Equals("upgrade",StringComparison.OrdinalIgnoreCase);
                Closing|=option.Equals("close",StringComparison.OrdinalIgnoreCase);
            }
        }

        public void Upgrade(ReadOnlySpan<char> list) {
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
                bool hit=slash==7 && item[..slash].Equals("fixture",StringComparison.OrdinalIgnoreCase)
                    && item[(slash+1)..].SequenceEqual("1");
                protocols=UpgradeTable.Step(protocols,hit?1:0);
            }
        }
    }
}
