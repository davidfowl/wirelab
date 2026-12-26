using System;

// The compiler reads this attribute by name. Direct's fixture drivers are
// not in Http11.dll, and their proofs read a compiler-generated MoveNext.
// Keep that shape here. Every method in the library uses runtime-async (#283).
namespace System.Runtime.CompilerServices
{
    [AttributeUsage(AttributeTargets.Method)]
    sealed class RuntimeAsyncMethodGenerationAttribute(bool runtimeAsync) : Attribute
    {
        public bool RuntimeAsync => runtimeAsync;
    }
}
