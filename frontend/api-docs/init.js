/* global SwaggerUIBundle, document */
// The API page at /docs (backend/app/main.py): a file of its own, because the
// content security policy allows no script inside a page.
const root = document.getElementById("swagger-ui");
SwaggerUIBundle({
  domNode: root,
  url: root.dataset.schema,
  layout: "BaseLayout",
  deepLinking: true,
  showExtensions: true,
  showCommonExtensions: true,
  // The server refuses a change that does not say it comes from Horde's pages.
  requestInterceptor: (request) => {
    request.headers["X-Horde-Request"] = "1";
    return request;
  },
});
