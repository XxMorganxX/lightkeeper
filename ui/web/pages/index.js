// Every page there is, in the order of the sidebar. A new page is one file in this folder and one line here.
//
// A page is an object:
//   name          what state.screen holds while it is open, its address `#name`, and its icon in lib/icons.js
//   address       the addresses that open it; what its first group matched goes to `arrive` and `shown`
//   nav           {label, count, group}: its line in the sidebar (core/router.js names the groups), or absent for
//                 a page opened from elsewhere.
//                 With `count` there is a #nav-<name>-count to write a number in
//   under, title  a page reached by a tab of the page it is under, in place of a line in the sidebar: the name of
//                 that page, and what its tab says. With `tabCount` the tab has a #nav-<name>-count
//   screen        the id of its element when that is not its name. A page index.html does not hold gets an
//                 empty one, and draws all of it
//   setUp()       once, when the page's settings (state.config) are known and before anything is read
//   start()       once, after the first read: read what it needs, and keep it fresh
//   arrive(part)  before it is shown; shown(part) right after
//   draw(force)   whenever something the page holds changed. Every page is asked, open or not
//   eventArrived(event)  each new event of the trace
// All but `name` and `address` may be left out.
import today from './today.js';
import merges from './merges.js';
import attention from './attention.js';
import activity from './activity.js';
import flow from './flow.js';
import lake from './lake.js';
import terminals from './terminals.js';
import learnings from './learnings.js';
import trash from './trash.js';
import scouts from './scouts.js';
import machines from './machines.js';
import sources from './sources.js';
import source from './source.js';
import keys from './keys.js';
import job from './job.js';
import nowhere from './nowhere.js';

export const PAGES = [today, attention, merges, lake, activity, flow, terminals, learnings, trash, scouts, sources, machines, keys, source, job, nowhere];
