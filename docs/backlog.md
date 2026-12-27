# Backlog

What Lightkeeper does not do yet, and what we know about each. Nothing here is promised. If you want to
take one on, open an issue first, so we agree on the shape. The first is the largest and the most wanted.

## Peer to peer: no machine is the host

### Today

You can use any number of machines, and one of them is the *host*. It holds the queue and the record; the
others join it. Every task, approval and result goes through the host. This is simple and has one clear
order of events. It has one cost: while the host is asleep or away, the other machines get no new work,
you can approve and accept nothing, and what they finish waits with them.

### What it would give

- You could approve, read and accept on whichever machine you have in front of you, also when it is
  offline.
- No machine would matter more than another. Losing one would lose neither the record nor the queue.
- Nothing to choose at the start, and nothing to move when you replace the computer that was the host.

### What makes it hard

The host decides things that must be decided once. Without it, two machines that cannot see each other
may both decide.

1. **Two machines handle the same task while apart.** You approve it on one, and withdraw or change it on
   the other. Or both have it approved, and both start it: paid twice, with two different results. Worse,
   both results get accepted, and two pull requests appear. Taking a task is safe today only because one
   database hands it out. Two machines that are apart cannot agree on who takes it, whatever the
   protocol. They can only avoid the clash beforehand or mend it afterwards.
2. **The trace is one order.** Each event has a number, and "this was approved before it started" can be
   read from it. With several writers, two events may have no order at all, and clocks differ. The trace
   must still show that no work began without an approval, that nothing was published without an
   acceptance, and that no event was changed or left out by a machine that sends its part later.
3. **Revoking a key.** Today a revoked key stops at once, because one service checks it. A machine that
   has not heard yet would still take it. That is worst for the case that matters most: a stolen laptop,
   whose key you revoke while it is offline, and which then meets another machine that has not heard
   either.
4. **Who may approve.** Today each machine with a page has a key that approves. The host made it, checks
   it on every press, and can end it. With peers that power has to work without a host to ask, so a
   machine that is lost or broken into keeps it until all the others have heard.
5. **Limits that count.** "At most five starts a day" and "two sessions at once" are counted in one
   place. Apart, each machine counts alone.
6. **Smaller things:** a database that every version must be able to read while machines update at
   different times, transcripts too large to copy everywhere, and the settings folder, which may differ
   from one machine to the next.

### A possible path

Each step is useful alone, and none makes the next one necessary.

1. **A host that can move** (below). It removes much of the need: the host is then a role you hand over.
2. **Read anywhere.** Each machine keeps a copy of the queue and the record, and shows the page from it,
   marked with its age. One writer still, so nothing can clash.
3. **Wishes made offline.** You approve or accept on a copy; it is kept as a signed wish and becomes an
   approval only when the host confirms it. If the task changed meanwhile, you are asked again: an
   approval already belongs to one exact text, and an acceptance to one exact commit.
4. **A signed trace for each machine.** Each machine writes its own chain of events, every event holding
   the fingerprint of the one before and those it had seen from the others. Together they give a partial
   order, which is honest: "these two happened apart". Rules such as "approved before started" are
   checked along the chain and not by the clock.
5. **A home for each task.** Each task belongs to one machine, the one with its repository, and only that
   one may start it. This avoids the first problem without voting, because a repository usually sits on
   one machine anyway. A task whose home is gone needs a person to move it, and the old home must drop
   the task when it comes back.
6. **Keys as signed statements** with a short life, which each machine renews when it meets another. A
   lost machine runs out by itself; revoking makes it sooner. How long is short is a choice between
   working offline and being safe after a loss.

What we would not do: elect a host automatically. With only two machines, neither can tell
"the other is gone" from "we are apart", and a guess gives two hosts.

Done means: a test that keeps two machines apart in every step of a task and joins them again shows no
work without an approval, nothing published twice or without an acceptance, and one trace that says
plainly what happened apart.

## A host that can move

Today: stop everything, copy the host's state by hand, and point the other machines at the new one.
Wanted: one command that hands the role over and is safe to interrupt. The old host must know that it is
no longer the host, also when it was off during the move, or two of them would hand out work. A count
that goes up with every move, and that each machine checks before it takes work, would settle that. Your
settings, keys and record must come along; keys must not lie readable on the way.

## Several subscriptions on one machine

Today every session on a machine uses the one Claude account in `~/.claude`. Other logins there
(`~/.claude-<name>`) are only watched: the page shows whether they work and how much of their plan is used.
Wanted: a machine that shares its work out among the accounts you name, and goes on with the next when one
is used up. What it needs: a login chosen when a job is claimed and kept to the end of the kept to the end of the round, since a
session is stored in the folder of the login that began it; the proof on each machine done with each of
them; the record saying which one did the work; and care that it is used as each provider's terms allow.

## Agents other than Claude Code

The worker starts Claude Code, and the isolation rests on its sandbox and its hooks. Another agent needs
an answer to each of these before it may do work: what confines it, what sees each tool call before it
happens and can refuse it, how it gives a result in a fixed form, and how the [proof on each
machine](../SECURITY.md#known-limits) is done with it. An agent that cannot be confined could still be
useful for reading, if it gets no tools.

## Windows

The parts talk over Unix sockets and SSH, runs are stopped by process group, and the sandbox is for macOS
and Linux. The Windows Subsystem for Linux is the likely first step, and may need little more than
somebody to try it and write down what happened.

## Scans that run the repository's tests

A scout only reads, so it cannot see that a test fails. To run the tests it would need a session that
runs commands before anyone approved anything. That should be a choice for each repository, off by
default, in the same isolation as a coding run and with no network.

## Security advisories

A scout has no network, so it cannot know that a dependency has a known hole. The worker could fetch a
public list, and hand the scout the part about what the repository uses. Open: which list, how old it may
be, and that the names of your dependencies then leave your machine. So it must be off until you turn it
on.
