---- MODULE Specfloor ----
EXTENDS Naturals
VARIABLES phase, reason, job, monitor, cpu, gpu, child
vars == <<phase, reason, job, monitor, cpu, gpu, child>>
Outcomes == {"done", "failed", "cancelled", "timeout", "crashed"}
Init == /\ phase = "start" /\ reason = "pending"
        /\ job = FALSE /\ monitor = FALSE /\ cpu = FALSE
        /\ gpu = "original" /\ child = FALSE
OpenJob == /\ phase = "start"
           /\ phase' = "owned" /\ job' = TRUE
           /\ UNCHANGED <<reason, monitor, cpu, gpu, child>>
Launch == /\ phase = "owned"
          /\ phase' = "sampling" /\ monitor' = TRUE /\ child' = TRUE
          /\ cpu' \in BOOLEAN /\ UNCHANGED <<reason, job, gpu>>
Attach == /\ phase = "start"
          /\ phase' = "sampling" /\ monitor' = TRUE
          /\ UNCHANGED <<reason, job, cpu, gpu, child>>
BeginCleanup == /\ phase \in {"start", "owned", "sampling"}
                /\ phase' = "closing" /\ reason' \in Outcomes
                /\ UNCHANGED <<job, monitor, cpu, gpu, child>>
CloseJob == /\ phase = "closing" /\ job
            /\ job' = FALSE /\ cpu' = FALSE /\ child' = FALSE
            /\ UNCHANGED <<phase, reason, monitor, gpu>>
CloseMonitor == /\ phase = "closing" /\ monitor
                /\ monitor' = FALSE
                /\ UNCHANGED <<phase, reason, job, cpu, gpu, child>>
Complete == /\ phase = "closing" /\ ~job /\ ~monitor
            /\ phase' = "complete"
            /\ UNCHANGED <<reason, job, monitor, cpu, gpu, child>>
Terminal == phase = "complete"
Next == OpenJob \/ Launch \/ Attach \/ BeginCleanup \/ CloseJob \/
        CloseMonitor \/ Complete \/ (Terminal /\ UNCHANGED vars)
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(BeginCleanup) /\ WF_vars(CloseJob)
        /\ WF_vars(CloseMonitor) /\ WF_vars(Complete)
Scoped == (cpu => job /\ child) /\ (child => job)
GpuUnchanged == gpu = "original"
Restored == Terminal => reason \in Outcomes /\ ~(job \/ monitor \/ cpu \/ child)
EventuallyRestored == <>Terminal
====
