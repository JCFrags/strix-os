#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifdef HAVE_LIBURING
#include <liburing.h>
#endif

#define STRIX_MAGIC "STRIXPK1"
#define STRIX_HEADER_SIZE 4096U
#define DEFAULT_CHUNK_BYTES (2U * 1024U * 1024U)
#define DEFAULT_QUEUE_DEPTH 8U
#define MAX_QUEUE_DEPTH 64U

struct strix_header {
    uint32_t version;
    uint32_t header_size;
    uint64_t alignment;
    uint64_t manifest_offset;
    uint64_t manifest_length;
    uint64_t data_offset;
    uint64_t total_size;
    uint64_t shard_count;
};

static uint32_t read_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static uint64_t read_le64(const uint8_t *p) {
    return (uint64_t)read_le32(p) | ((uint64_t)read_le32(p + 4) << 32);
}

static int parse_header(const uint8_t *buf, struct strix_header *hdr) {
    if (memcmp(buf, STRIX_MAGIC, 8) != 0) {
        fprintf(stderr, "error: invalid .strixpack magic\n");
        return -1;
    }
    hdr->version = read_le32(buf + 8);
    hdr->header_size = read_le32(buf + 12);
    hdr->alignment = read_le64(buf + 16);
    hdr->manifest_offset = read_le64(buf + 24);
    hdr->manifest_length = read_le64(buf + 32);
    hdr->data_offset = read_le64(buf + 40);
    hdr->total_size = read_le64(buf + 48);
    hdr->shard_count = read_le64(buf + 56);

    if (hdr->version != 1 || hdr->header_size != STRIX_HEADER_SIZE) {
        fprintf(stderr, "error: unsupported .strixpack version/header_size\n");
        return -1;
    }
    if (hdr->alignment < 4096 || (hdr->alignment & (hdr->alignment - 1)) != 0) {
        fprintf(stderr, "error: invalid alignment %" PRIu64 "\n", hdr->alignment);
        return -1;
    }
    if (hdr->data_offset > hdr->total_size) {
        fprintf(stderr, "error: data_offset exceeds total_size\n");
        return -1;
    }
    return 0;
}

static double now_monotonic_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static int open_with_fallback(const char *path, bool want_direct, bool *used_direct) {
    int fd = -1;
    if (want_direct) {
        fd = open(path, O_RDONLY | O_DIRECT);
        if (fd >= 0) {
            *used_direct = true;
            return fd;
        }
        if (errno != EINVAL && errno != EOPNOTSUPP && errno != EPERM) {
            return -1;
        }
    }
    fd = open(path, O_RDONLY);
    if (fd >= 0) {
        *used_direct = false;
    }
    return fd;
}

static int read_all_pread(int fd, uint64_t start_off, uint64_t end_off,
                          void *buf, size_t chunk_bytes, uint64_t *bytes_read_out) {
    uint64_t offset = start_off;
    uint64_t total = 0;

    while (offset < end_off) {
        uint64_t rem = end_off - offset;
        size_t to_read = rem < (uint64_t)chunk_bytes ? (size_t)rem : chunk_bytes;
        ssize_t n = pread(fd, buf, to_read, (off_t)offset);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return -errno;
        }
        if (n == 0) {
            break;
        }
        offset += (uint64_t)n;
        total += (uint64_t)n;
    }
    *bytes_read_out = total;
    return 0;
}

#ifdef HAVE_LIBURING
static int read_all_uring(int fd, uint64_t start_off, uint64_t end_off,
                          void **bufs, size_t chunk_bytes, unsigned qd,
                          uint64_t *bytes_read_out) {
    struct io_uring ring;
    int rc = io_uring_queue_init(qd, &ring, 0);
    if (rc < 0) {
        return rc;
    }

    uint64_t next_off = start_off;
    uint64_t total = 0;
    unsigned inflight = 0;
    int err = 0;

    for (unsigned i = 0; i < qd && next_off < end_off; i++) {
        struct io_uring_sqe *sqe = io_uring_get_sqe(&ring);
        if (!sqe) {
            err = -ENOMEM;
            break;
        }
        uint64_t rem = end_off - next_off;
        size_t len = rem < (uint64_t)chunk_bytes ? (size_t)rem : chunk_bytes;
        io_uring_prep_read(sqe, fd, bufs[i], (unsigned)len, next_off);
        io_uring_sqe_set_data64(sqe, (uint64_t)i);
        next_off += len;
        inflight++;
    }

    if (!err && inflight > 0) {
        rc = io_uring_submit(&ring);
        if (rc < 0) {
            err = rc;
        }
    }

    while (!err && inflight > 0) {
        struct io_uring_cqe *cqe = NULL;
        rc = io_uring_wait_cqe(&ring, &cqe);
        if (rc < 0) {
            if (rc == -EINTR) {
                continue;
            }
            err = rc;
            break;
        }
        unsigned slot = (unsigned)io_uring_cqe_get_data64(cqe);
        int res = cqe->res;
        io_uring_cqe_seen(&ring, cqe);
        inflight--;

        if (res < 0) {
            err = res;
            break;
        }
        total += (uint64_t)res;

        if (next_off < end_off) {
            struct io_uring_sqe *sqe = io_uring_get_sqe(&ring);
            if (!sqe) {
                err = -ENOMEM;
                break;
            }
            uint64_t rem = end_off - next_off;
            size_t len = rem < (uint64_t)chunk_bytes ? (size_t)rem : chunk_bytes;
            io_uring_prep_read(sqe, fd, bufs[slot], (unsigned)len, next_off);
            io_uring_sqe_set_data64(sqe, (uint64_t)slot);
            next_off += len;
            inflight++;
            rc = io_uring_submit(&ring);
            if (rc < 0) {
                err = rc;
                break;
            }
        }
    }

    io_uring_queue_exit(&ring);
    if (!err) {
        *bytes_read_out = total;
    }
    return err;
}
#endif

static void usage(const char *prog) {
    fprintf(stderr,
            "Usage: %s <file.strixpack> [--chunk-bytes N] [--queue-depth N] "
            "[--buffered] [--json]\n",
            prog);
}

int main(int argc, char **argv) {
    const char *path = NULL;
    size_t chunk_bytes = DEFAULT_CHUNK_BYTES;
    unsigned queue_depth = DEFAULT_QUEUE_DEPTH;
    bool want_direct = true;
    bool json_out = false;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--json") == 0) {
            json_out = true;
        } else if (strcmp(argv[i], "--buffered") == 0) {
            want_direct = false;
        } else if (strcmp(argv[i], "--chunk-bytes") == 0 && i + 1 < argc) {
            chunk_bytes = (size_t)strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--queue-depth") == 0 && i + 1 < argc) {
            queue_depth = (unsigned)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "-h") == 0 || strcmp(argv[i], "--help") == 0) {
            usage(argv[0]);
            return 0;
        } else if (argv[i][0] != '-' && path == NULL) {
            path = argv[i];
        } else {
            usage(argv[0]);
            return 2;
        }
    }

    if (!path) {
        usage(argv[0]);
        return 2;
    }
    if (chunk_bytes < 4096 || (chunk_bytes % 4096) != 0) {
        fprintf(stderr, "error: --chunk-bytes must be a multiple of 4096\n");
        return 2;
    }
    if (queue_depth == 0 || queue_depth > MAX_QUEUE_DEPTH) {
        fprintf(stderr, "error: --queue-depth must be in [1, %u]\n", MAX_QUEUE_DEPTH);
        return 2;
    }

    bool used_direct = false;
    int fd = open_with_fallback(path, want_direct, &used_direct);
    if (fd < 0) {
        perror("open");
        return 1;
    }

    void *hdr_buf = NULL;
    if (posix_memalign(&hdr_buf, 4096, STRIX_HEADER_SIZE) != 0) {
        fprintf(stderr, "error: posix_memalign failed for header\n");
        close(fd);
        return 1;
    }

    ssize_t hn = pread(fd, hdr_buf, STRIX_HEADER_SIZE, 0);
    if (hn < 0 && used_direct && (errno == EINVAL || errno == EOPNOTSUPP)) {
        /* Some filesystems accept O_DIRECT on open() but reject it on read(). */
        close(fd);
        fd = open(path, O_RDONLY);
        if (fd < 0) {
            perror("open fallback");
            free(hdr_buf);
            return 1;
        }
        used_direct = false;
        hn = pread(fd, hdr_buf, STRIX_HEADER_SIZE, 0);
    }
    if (hn != (ssize_t)STRIX_HEADER_SIZE) {
        fprintf(stderr, "error: failed to read %u-byte header (got %zd, errno=%d)\n",
                STRIX_HEADER_SIZE, hn, errno);
        free(hdr_buf);
        close(fd);
        return 1;
    }

    struct strix_header hdr;
    if (parse_header((const uint8_t *)hdr_buf, &hdr) != 0) {
        free(hdr_buf);
        close(fd);
        return 1;
    }
    free(hdr_buf);

    size_t buf_align = (size_t)hdr.alignment;
    if (buf_align > (2U * 1024U * 1024U)) {
        buf_align = 2U * 1024U * 1024U;
    }
    if (buf_align < 4096U) {
        buf_align = 4096U;
    }

    unsigned num_bufs = 1;
#ifdef HAVE_LIBURING
    num_bufs = queue_depth;
#endif

    void **bufs = calloc(num_bufs, sizeof(void *));
    if (!bufs) {
        fprintf(stderr, "error: out of memory\n");
        close(fd);
        return 1;
    }
    for (unsigned i = 0; i < num_bufs; i++) {
        if (posix_memalign(&bufs[i], buf_align, chunk_bytes) != 0) {
            fprintf(stderr, "error: posix_memalign failed\n");
            for (unsigned j = 0; j < i; j++) {
                free(bufs[j]);
            }
            free(bufs);
            close(fd);
            return 1;
        }
    }

    uint64_t bytes_read = 0;
    bool used_uring = false;
    double t0 = now_monotonic_sec();
    int rc = 0;

#ifdef HAVE_LIBURING
    rc = read_all_uring(fd, hdr.data_offset, hdr.total_size, bufs, chunk_bytes,
                        queue_depth, &bytes_read);
    if (rc == 0) {
        used_uring = true;
    } else if (rc == -ENOSYS || rc == -EPERM) {
        /* Fallback to pread if io_uring is disabled by seccomp/kernel. */
        rc = read_all_pread(fd, hdr.data_offset, hdr.total_size, bufs[0],
                            chunk_bytes, &bytes_read);
    }
#else
    rc = read_all_pread(fd, hdr.data_offset, hdr.total_size, bufs[0],
                        chunk_bytes, &bytes_read);
#endif

    if (rc == -EINVAL && used_direct) {
        close(fd);
        fd = open(path, O_RDONLY);
        if (fd < 0) {
            perror("open fallback");
            for (unsigned i = 0; i < num_bufs; i++) {
                free(bufs[i]);
            }
            free(bufs);
            return 1;
        }
        used_direct = false;
        used_uring = false;
        t0 = now_monotonic_sec();
        rc = read_all_pread(fd, hdr.data_offset, hdr.total_size, bufs[0],
                            chunk_bytes, &bytes_read);
    }

    double elapsed = now_monotonic_sec() - t0;

    for (unsigned i = 0; i < num_bufs; i++) {
        free(bufs[i]);
    }
    free(bufs);
    close(fd);

    if (rc != 0) {
        fprintf(stderr, "error: read failed: %s\n", strerror(-rc));
        return 1;
    }

    const char *mode = used_uring
                           ? (used_direct ? "io_uring+O_DIRECT" : "io_uring+buffered")
                           : (used_direct ? "pread+O_DIRECT" : "pread+buffered");
    double gib = (double)bytes_read / (1024.0 * 1024.0 * 1024.0);
    double gib_s = elapsed > 0.0 ? gib / elapsed : 0.0;

    if (json_out) {
        printf("{\"bytes_read\": %" PRIu64 ", \"elapsed_sec\": %.6f, "
               "\"gib_per_sec\": %.4f, \"mode\": \"%s\", \"alignment\": %" PRIu64
               ", \"shards\": %" PRIu64 "}\n",
               bytes_read, elapsed, gib_s, mode, hdr.alignment, hdr.shard_count);
    } else {
        printf("mode=%s bytes_read=%" PRIu64 " elapsed_sec=%.6f throughput_gib_s=%.4f\n",
               mode, bytes_read, elapsed, gib_s);
    }

    return 0;
}
