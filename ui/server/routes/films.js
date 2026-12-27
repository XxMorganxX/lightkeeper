// Videos of a proposal or a plan (SPEC, Films).
export default [
  {
    pattern: /^\/v1\/films\/(scout_task(?=\/SC-)|research_plan(?=\/jb_))\/(SC-[0-9]{1,9}|jb_[0-9a-f]{12}-[1-9][0-9]{0,5})\/video$/,
    build: (kind, id) => `/v1/films/${kind}/${id}/video`,
    methods: { GET: { role: 'approver', query: {}, video: true } },
  },
];
