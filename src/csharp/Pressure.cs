using System;

namespace Http11;

internal enum AdmissionMode : uint { Open, Drain, Refuse }

// #437. Only the sampler advances this state. See spec/OVERLOAD.md.
// Open still requires every existing hard budget to grant admission.
internal readonly record struct Pressure(AdmissionMode Mode, uint CoolSamples)
{
    internal readonly record struct Limits(uint Low, uint Drain, uint Refuse, uint RecoverySamples)
    {
        internal bool Valid => Low < Drain && Drain < Refuse && Refuse <= 1000 &&
            RecoverySamples is > 0 and <= ushort.MaxValue;
    }

    internal Pressure? Sample(Limits limits, uint cpu, uint memory)
    {
        if (!limits.Valid || Mode > AdmissionMode.Refuse || CoolSamples >= limits.RecoverySamples ||
            (Mode == AdmissionMode.Open && CoolSamples != 0)) return null;

        uint peak = Math.Max(cpu, memory);
        if (peak > 1000) return new Pressure(); // No fresh pair. Fall back to fixed limits.
        if (peak >= limits.Refuse) return new Pressure(AdmissionMode.Refuse, 0);
        if (Mode == AdmissionMode.Open)
            return peak >= limits.Drain ? new Pressure(AdmissionMode.Drain, 0) : this;

        // Do not downgrade Refuse on the way down through Drain.
        if (peak > limits.Low) return new Pressure(Mode, 0);
        return CoolSamples + 1 == limits.RecoverySamples
            ? new Pressure() : new Pressure(Mode, CoolSamples + 1);
    }
}
