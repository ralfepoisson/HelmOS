const http = require("node:http");

const supertest = require("supertest");

const HTTP_METHODS = ["delete", "get", "head", "options", "patch", "post", "put"];

function closeAfterResponse(request, server) {
  const end = request.end.bind(request);
  request.end = (callback) => {
    end((requestError, response) => {
      server.close((closeError) => {
        const serverError =
          closeError && closeError.code !== "ERR_SERVER_NOT_RUNNING" ? closeError : null;
        callback(requestError ?? serverError, response);
      });
    });
    return request;
  };
  return request;
}

async function createOwnedTestRequest(app) {
  const server = http.createServer(app);
  await new Promise((resolve, reject) => {
    const onError = (error) => reject(error);
    server.once("error", onError);
    server.listen(0, "127.0.0.1", () => {
      server.off("error", onError);
      resolve();
    });
  });

  const client = supertest(server);
  const ownedRequest = {
    address: () => server.address(),
  };
  for (const method of HTTP_METHODS) {
    ownedRequest[method] = (...args) => closeAfterResponse(client[method](...args), server);
  }
  return ownedRequest;
}

module.exports = {
  createOwnedTestRequest,
};
