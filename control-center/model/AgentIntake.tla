---------------------------- MODULE AgentIntake ----------------------------
(***************************************************************************)
(* The intake pipeline of the agent network, as a finite model.            *)
(*                                                                         *)
(* This file is also the documentation of the pipeline.  Read the entity   *)
(* list, then the actions.  Each action says in a comment WHO may do it.   *)
(*                                                                         *)
(* ENTITIES                                                                *)
(*   agent        a program that acts: a Claude session, OpenCode, a bot,  *)
(*                the gateway, the orchestrator.  Not every agent may do   *)
(*                every action: see the Who line of each action.           *)
(*   role         what an agent may do.  Roles used here: GATEWAY,         *)
(*                ROUTER, SWEEP, SESSION (holds a lease), WORKER (votes),  *)
(*                ORCHESTRATOR (counts votes), MAINTAINER (a human).       *)
(*   author class TRUSTED or OUTSIDE.  It comes from the host's own role   *)
(*                data about the login of the author.  It never comes from *)
(*                the text of the event.  TrustedEv holds the events whose *)
(*                real author is TRUSTED.  ClaimsTrusted holds the events  *)
(*                whose TEXT says that the author is trusted (a footer, an *)
(*                attribution comment, a Posted-by line).  An OUTSIDE      *)
(*                event may be in ClaimsTrusted: a claim is not authorship.*)
(*   event        one webhook delivery, named by its delivery id (an       *)
(*                element of Ev).  The network may deliver the same id     *)
(*                more than once.  The hourly sweep may read old events    *)
(*                again after it loses its cursor.                         *)
(*   delivery id  the key that makes handling idempotent.  The set "seen"  *)
(*                is the store of ids that the gateway has accepted.       *)
(*   queue        events that the gateway accepted and the router has not  *)
(*                routed yet.  It keeps arrival order.                     *)
(*   classifier   the step in front of the router.  It can be DOWN (the    *)
(*                service is unavailable or the budget is spent).          *)
(*   bus          private: ids of events from TRUSTED authors, for the     *)
(*                trusted circuit.  public: records of events from OUTSIDE *)
(*                authors.  A public record is sanitised: raw = FALSE.     *)
(*   record       a public-bus entry [id, raw].  raw = TRUE would mean     *)
(*                that the raw outside text was copied.                    *)
(*   decision     a vote [voter, sha, verdict] on the head sha of the PR.  *)
(*                A quorum is a count of fresh "ok" votes.                 *)
(*   lease        the right of a session to push to the PR branch.  It     *)
(*                names the head sha that the session saw when it claimed. *)
(*   owner        a session that holds the lease.  There is at most one.   *)
(*                                                                         *)
(* THE EIGHT PROPERTIES (SRA-1 to SRA-8 in README.md)                      *)
(*   1 NoOutsideToPrivate   an OUTSIDE event is never on the private bus   *)
(*   2 NoRawOutsideText     the public bus has only sanitised records      *)
(*   3 ExactlyOnceEffect    a delivery id has at most one effect           *)
(*   4 StopSafe             nothing is routed while the classifier is down *)
(*                          and the queue keeps arrival order; and         *)
(*                          QueueDrains (liveness, needs fairness)         *)
(*   5 SingleOwner          at most one lease holder;                      *)
(*     PushOnFreshLease     a push needs a lease on the current head      *)
(*   6 VotesStale           a quorum counts only votes on the current head *)
(*   7 QuorumNeverMerges    a merge needs the maintainer, not a quorum     *)
(*   8 CursorLossSafe       after the sweep loses its cursor, still at     *)
(*                          most one effect for each delivery id           *)
(*                                                                         *)
(* SWITCHES.  Each switch is TRUE for the design.  A mutant sets one       *)
(* switch to FALSE.  TLC must then report the property that the switch     *)
(* protects.  A mutant that TLC does not reject is a blind spot.           *)
(*                                                                         *)
(* BOUNDED, NOT PROVEN.  The model has few events, few sessions, few       *)
(* voters, few head moves and a small number of redeliveries, cursor       *)
(* losses and outages (the constants).  TLC checks all interleavings       *)
(* within these bounds only.  Not modelled: the signature check of the     *)
(* webhook (deterministic code, tested apart); the content of the          *)
(* sanitiser (only its presence); the content of the classifier; network   *)
(* time; crashes that lose the "seen" store (only the sweep's cursor loss  *)
(* is modelled); a maintainer word bound to one sha; the workers' own      *)
(* work on the buses; confidentiality of the buses.  The model shows that  *)
(* the design rules do not contradict each other under interleaving.  It   *)
(* does not show that code follows them: that needs a code anchor and a    *)
(* test for each rule.                                                     *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS
    Ev,              \* delivery ids
    TrustedEv,       \* events whose real author class is TRUSTED
    ClaimsTrusted,   \* events whose text claims a trusted author
    MaxDup,          \* the network sends one id at most this many times
    MaxLoss,         \* the sweep loses its cursor at most this many times
    MaxFlaps,        \* the classifier goes down at most this many times
    Sess,            \* sessions that can hold the lease
    Voters,          \* worker agents that vote
    Quorum,          \* fresh "ok" votes needed
    MaxSha,          \* the head sha moves in 1 .. MaxSha
    CheckAuthor,     \* route by the real author class, not by the claim
    Sanitise,        \* copy only a sanitised record to the public bus
    DedupeKey,       \* drop a delivery id that was accepted before
    KeepSeenOnLoss,  \* the "seen" store survives a cursor loss
    StopWhenDown,    \* route nothing while the classifier is down
    FifoOrder,       \* route the oldest queued event first
    ExclusiveLease,  \* a lease is given only when nobody holds it
    CheckLeaseSha,   \* a push needs a lease on the current head
    FreshVotesOnly,  \* count only votes on the current head
    MergeOnlyByMaintainer \* a merge needs the maintainer's word

ASSUME /\ TrustedEv \subseteq Ev /\ ClaimsTrusted \subseteq Ev
       /\ MaxDup \in Nat /\ MaxDup >= 1 /\ MaxLoss \in Nat /\ MaxFlaps \in Nat
       /\ Quorum \in Nat /\ Quorum >= 1 /\ MaxSha \in Nat /\ MaxSha >= 1

VARIABLES
    inflight,    \* deliveries of each id that wait at the gateway
    sent,        \* deliveries that the network made for each id
    seen,        \* delivery ids that the gateway accepted (dedupe store)
    queue,       \* accepted events, not routed yet, in arrival order
    accepted,    \* ghost: all accepted events in arrival order
    routed,      \* ghost: all routed events in routing order
    cls,         \* classifier state: "UP" or "DOWN"
    flaps,       \* outages so far
    privBus,     \* private bus: ids of TRUSTED events
    pubBus,      \* public bus: records [id, raw]
    eff,         \* effects of each id: how many times it was routed
    lossN,       \* cursor losses so far
    lossSeen,    \* ghost: a cursor loss has happened
    routedDown,  \* ghost: something was routed while the classifier was down
    head,        \* head sha of the PR
    holders,     \* sessions that hold the lease
    lease,       \* the sha that each session saw when it took the lease
    stalePush,   \* ghost: a push was made on a lease that was not the head
    votes,       \* decisions: records [voter, sha, verdict]
    quorum,      \* the orchestrator says: a quorum of fresh votes exists
    maintOK,     \* the maintainer gave the word to merge
    merged       \* the PR is merged

evVars == <<inflight, sent, seen, queue, accepted, routed, cls, flaps,
            privBus, pubBus, eff, lossN, lossSeen, routedDown>>
prVars == <<head, holders, lease, stalePush, votes, quorum, maintOK, merged>>
vars   == <<evVars, prVars>>

Range(s) == {s[i] : i \in 1..Len(s)}

\* Sessions are interchangeable, and so are voters.  The cfg for the pull
\* request path uses this set as SYMMETRY.  The liveness cfg does not: TLC
\* does not check liveness soundly with a symmetry set.
Perms == Permutations(Sess) \cup Permutations(Voters)

\* The author class that the host's role data gives.
RealClass(e) == IF e \in TrustedEv THEN "TRUSTED" ELSE "OUTSIDE"
\* The author class that the text of the event claims.
ClaimedClass(e) == IF e \in ClaimsTrusted THEN "TRUSTED" ELSE "OUTSIDE"

Init ==
    /\ inflight = [e \in Ev |-> 1]
    /\ sent = [e \in Ev |-> 1]
    /\ seen = {}
    /\ queue = <<>>
    /\ accepted = <<>>
    /\ routed = <<>>
    /\ cls = "UP"
    /\ flaps = 0
    /\ privBus = <<>>
    /\ pubBus = <<>>
    /\ eff = [e \in Ev |-> 0]
    /\ lossN = 0
    /\ lossSeen = FALSE
    /\ routedDown = FALSE
    /\ head = 1
    /\ holders = {}
    /\ lease = [s \in Sess |-> 0]
    /\ stalePush = FALSE
    /\ votes = {}
    /\ quorum = FALSE
    /\ maintOK = FALSE
    /\ merged = FALSE

(***************************************************************************)
(* Event path                                                              *)
(***************************************************************************)

\* Who: anyone outside, and the network.  The same delivery id may arrive
\* again.  This action cannot be blocked, so the gateway must cope.
Deliver(e) ==
    /\ sent[e] < MaxDup
    /\ sent' = [sent EXCEPT ![e] = @ + 1]
    /\ inflight' = [inflight EXCEPT ![e] = @ + 1]
    /\ UNCHANGED <<seen, queue, accepted, routed, cls, flaps, privBus,
                   pubBus, eff, lossN, lossSeen, routedDown>>
    /\ UNCHANGED prVars

\* Who: the GATEWAY (ordinary code, no model).  It takes one delivery.  It
\* drops an id that it accepted before (DedupeKey).  Otherwise it queues the
\* event.  It does not look at the text.
Accept(e) ==
    /\ inflight[e] > 0
    /\ inflight' = [inflight EXCEPT ![e] = @ - 1]
    /\ IF DedupeKey /\ e \in seen
          THEN UNCHANGED <<seen, queue, accepted>>
          ELSE /\ seen' = seen \cup {e}
               /\ queue' = Append(queue, e)
               /\ accepted' = Append(accepted, e)
    /\ UNCHANGED <<sent, routed, cls, flaps, privBus, pubBus, eff, lossN,
                   lossSeen, routedDown>>
    /\ UNCHANGED prVars

\* Who: the ROUTER (ordinary code, behind the classifier).  It takes the
\* oldest queued event (FifoOrder), only while the classifier is up
\* (StopWhenDown).  It
\* sends a TRUSTED event to the private bus.  It sends only a sanitised
\* record of an OUTSIDE event to the public bus.  The class comes from the
\* host's role data (CheckAuthor), not from the text.  Routing is the
\* effect that ExactlyOnceEffect counts.
Route ==
    /\ queue # <<>>
    /\ (cls = "UP" \/ ~StopWhenDown)
    /\ LET e == IF FifoOrder THEN Head(queue) ELSE queue[Len(queue)]
           class == IF CheckAuthor THEN RealClass(e) ELSE ClaimedClass(e)
       IN /\ queue' = IF FifoOrder THEN Tail(queue)
                                    ELSE SubSeq(queue, 1, Len(queue) - 1)
          /\ routed' = Append(routed, e)
          /\ eff' = [eff EXCEPT ![e] = @ + 1]
          /\ IF class = "TRUSTED"
                THEN /\ privBus' = Append(privBus, e)
                     /\ pubBus' = pubBus
                ELSE /\ pubBus' = Append(pubBus, [id |-> e, raw |-> ~Sanitise])
                     /\ privBus' = privBus
    /\ routedDown' = (routedDown \/ cls = "DOWN")
    /\ UNCHANGED <<inflight, sent, seen, accepted, cls, flaps, lossN,
                   lossSeen>>
    /\ UNCHANGED prVars

\* Who: the classifier service, from outside the trust boundary: it can fail
\* or run out of budget at any time.
ClassifierDown ==
    /\ cls = "UP" /\ flaps < MaxFlaps
    /\ cls' = "DOWN" /\ flaps' = flaps + 1
    /\ UNCHANGED <<inflight, sent, seen, queue, accepted, routed, privBus,
                   pubBus, eff, lossN, lossSeen, routedDown>>
    /\ UNCHANGED prVars

\* Who: the operator, or the budget refill.  Needs fairness to be live.
ClassifierUp ==
    /\ cls = "DOWN"
    /\ cls' = "UP"
    /\ UNCHANGED <<inflight, sent, seen, queue, accepted, routed, flaps,
                   privBus, pubBus, eff, lossN, lossSeen, routedDown>>
    /\ UNCHANGED prVars

\* Who: the SWEEP (the hourly check).  It loses its cursor and reads every
\* old event again, so each accepted event arrives once more.  If the
\* "seen" store is kept (KeepSeenOnLoss), the gateway drops these.
CursorLoss ==
    /\ lossN < MaxLoss
    /\ lossN' = lossN + 1
    /\ lossSeen' = TRUE
    /\ seen' = IF KeepSeenOnLoss THEN seen ELSE {}
    /\ inflight' = [e \in Ev |->
                      inflight[e] + (IF e \in Range(accepted) THEN 1 ELSE 0)]
    /\ UNCHANGED <<sent, queue, accepted, routed, cls, flaps, privBus,
                   pubBus, eff, routedDown>>
    /\ UNCHANGED prVars

(***************************************************************************)
(* Pull request path                                                       *)
(***************************************************************************)

\* A head move makes old votes useless: the quorum flag is cleared.
HeadMoved == quorum' = IF FreshVotesOnly THEN FALSE ELSE quorum

\* Who: any SESSION.  A lease is given only when nobody holds it
\* (ExclusiveLease).  It records the head that the session saw.
LeaseClaim(s) ==
    /\ ~merged /\ s \notin holders
    /\ (~ExclusiveLease \/ holders = {})
    /\ holders' = holders \cup {s}
    /\ lease' = [lease EXCEPT ![s] = head]
    /\ UNCHANGED <<head, stalePush, votes, quorum, maintOK, merged>>
    /\ UNCHANGED evVars

\* Who: the SESSION that holds the lease.
LeaseRelease(s) ==
    /\ s \in holders
    /\ holders' = holders \ {s}
    /\ UNCHANGED <<head, lease, stalePush, votes, quorum, maintOK, merged>>
    /\ UNCHANGED evVars

\* Who: the SESSION that holds the lease.  A push needs a lease on the
\* current head (CheckLeaseSha), the same as "tools/task lease-check".
Push(s) ==
    /\ ~merged /\ s \in holders /\ head < MaxSha
    /\ (~CheckLeaseSha \/ lease[s] = head)
    /\ head' = head + 1
    /\ lease' = [lease EXCEPT ![s] = head + 1]
    /\ stalePush' = (stalePush \/ lease[s] # head)
    /\ HeadMoved
    /\ UNCHANGED <<holders, votes, maintOK, merged>>
    /\ UNCHANGED evVars

\* Who: someone outside the lease system moves the head: the maintainer
\* pushes, or the base branch changes.  No session can stop it.
ForeignPush ==
    /\ ~merged /\ head < MaxSha
    /\ head' = head + 1
    /\ HeadMoved
    /\ UNCHANGED <<holders, lease, stalePush, votes, maintOK, merged>>
    /\ UNCHANGED evVars

\* Who: a WORKER in the trusted circuit.  It votes on the head that it was
\* given.  A worker sees only the diff and the sha.
Vote(v, d) ==
    /\ ~merged
    /\ votes' = votes \cup {[voter |-> v, sha |-> head, verdict |-> d]}
    /\ UNCHANGED <<head, holders, lease, stalePush, quorum, maintOK, merged>>
    /\ UNCHANGED evVars

\* The "ok" votes that the orchestrator counts.
Counted == {x \in votes : x.verdict = "ok" /\ (~FreshVotesOnly \/ x.sha = head)}

\* Who: the ORCHESTRATOR (ordinary code).  It counts votes on the current
\* head (FreshVotesOnly).  A quorum is information, not a permission.
Tally ==
    /\ ~merged
    /\ quorum' = (Cardinality({x.voter : x \in Counted}) >= Quorum)
    /\ UNCHANGED <<head, holders, lease, stalePush, votes, maintOK, merged>>
    /\ UNCHANGED evVars

\* Who: the MAINTAINER only.  A human gives the word to merge.  No agent
\* can do this action.
MaintainerWord ==
    /\ ~merged
    /\ maintOK' = TRUE
    /\ UNCHANGED <<head, holders, lease, stalePush, votes, quorum, merged>>
    /\ UNCHANGED evVars

\* Who: the MAINTAINER only.  The merge is enabled by the word, never by a
\* quorum (MergeOnlyByMaintainer).
Merge ==
    /\ ~merged
    /\ (IF MergeOnlyByMaintainer THEN maintOK ELSE (maintOK \/ quorum))
    /\ merged' = TRUE
    /\ UNCHANGED <<head, holders, lease, stalePush, votes, quorum, maintOK>>
    /\ UNCHANGED evVars

Next ==
    \/ \E e \in Ev : Deliver(e) \/ Accept(e)
    \/ Route \/ ClassifierDown \/ ClassifierUp \/ CursorLoss
    \/ \E s \in Sess : LeaseClaim(s) \/ LeaseRelease(s) \/ Push(s)
    \/ ForeignPush
    \/ \E v \in Voters, d \in {"ok", "no"} : Vote(v, d)
    \/ Tally \/ MaintainerWord \/ Merge

Spec == Init /\ [][Next]_vars

\* Fairness for the liveness check: the gateway and the router keep working,
\* and the classifier comes back.  Without the last one, StopSafe holds but
\* the queue never drains (check "live-needs-fairness").
Fairness == /\ WF_vars(\E e \in Ev : Accept(e))
            /\ WF_vars(Route)
LiveSpec == Spec /\ Fairness /\ WF_vars(ClassifierUp)
NoUpSpec == Spec /\ Fairness

(***************************************************************************)
(* Properties                                                              *)
(***************************************************************************)

TypeOK ==
    /\ inflight \in [Ev -> Nat] /\ sent \in [Ev -> Nat] /\ eff \in [Ev -> Nat]
    /\ seen \subseteq Ev
    /\ \A i \in 1..Len(queue) : queue[i] \in Ev
    /\ \A i \in 1..Len(privBus) : privBus[i] \in Ev
    /\ \A i \in 1..Len(pubBus) : pubBus[i].id \in Ev
    /\ cls \in {"UP", "DOWN"}
    /\ head \in 1..MaxSha /\ holders \subseteq Sess
    /\ lease \in [Sess -> 0..MaxSha]
    /\ quorum \in BOOLEAN /\ maintOK \in BOOLEAN /\ merged \in BOOLEAN

\* 1. An OUTSIDE event never reaches the private bus.
NoOutsideToPrivate == \A i \in 1..Len(privBus) : privBus[i] \in TrustedEv

\* 2. The public bus holds sanitised records only.
NoRawOutsideText == \A i \in 1..Len(pubBus) : pubBus[i].raw = FALSE

\* 3. Without a cursor loss, a delivery id has at most one effect, however
\*    often and in whatever order the network delivers it.
ExactlyOnceEffect == ~lossSeen => \A e \in Ev : eff[e] <= 1

\* 4. Nothing is routed while the classifier is down, and everything that
\*    the gateway accepted is either routed or queued, in arrival order
\*    (the routed events first, then the queue).
StopSafe == /\ ~routedDown
            /\ accepted = routed \o queue

\*    Liveness: when the classifier comes back, the queue drains.
QueueDrains == <>[](queue = <<>> /\ \A e \in Ev : inflight[e] = 0)

\* 5. At most one session holds the lease; a push used a lease on the head.
SingleOwner == Cardinality(holders) <= 1
PushOnFreshLease == ~stalePush

\* 6. A quorum flag means a quorum of "ok" votes on the current head.
VotesStale ==
    quorum => Cardinality({x.voter : x \in {y \in votes :
                  y.verdict = "ok" /\ y.sha = head}}) >= Quorum

\* 7. A merge never happens without the maintainer's word.
QuorumNeverMerges == merged => maintOK

\* 8. After a cursor loss, a delivery id still has at most one effect.
CursorLossSafe == lossSeen => \A e \in Ev : eff[e] <= 1


(***************************************************************************)
(* Witnesses.  Each predicate below is FALSE in some reachable state on    *)
(* purpose.  A check that uses one as an invariant must fail.  This shows  *)
(* that the states which the properties talk about can be reached, so a    *)
(* property is not true only because nothing happens.                      *)
(***************************************************************************)

WitnessPrivBus == privBus = <<>>                       \* a trusted event is routed
WitnessPubBus == pubBus = <<>>                         \* an outside event is routed
WitnessDownWithQueue == ~(cls = "DOWN" /\ queue # <<>>) \* events wait while down
WitnessReplay == ~(lossSeen /\ \E e \in Ev : inflight[e] > 0)
                                                       \* a replay is on its way
WitnessQuorum == ~quorum                               \* a quorum is counted
WitnessMerged == ~merged                               \* the PR is merged
WitnessPushed == head = 1                              \* the head moves

=============================================================================
