/**
 * SimpleHTTP — Sample JavaScript File
 * This file exists to test that the server correctly serves
 * JavaScript files with the application/javascript MIME type.
 */

document.addEventListener("DOMContentLoaded", () => {
    console.log("SimpleHTTP Server — JavaScript loaded successfully!");
    console.log(`Page loaded at: ${new Date().toLocaleTimeString()}`);
    console.log(`User-Agent: ${navigator.userAgent}`);
});
