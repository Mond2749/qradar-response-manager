package qrm.test;

import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.Driver;
import java.sql.DriverManager;
import java.sql.DriverPropertyInfo;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.sql.SQLException;
import java.sql.SQLFeatureNotSupportedException;
import java.sql.Statement;
import java.util.Properties;
import java.util.logging.Logger;

public final class FakeDriver implements Driver {
    static {
        try {
            DriverManager.registerDriver(new FakeDriver());
        } catch (SQLException ex) {
            throw new ExceptionInInitializerError(ex);
        }
    }

    @Override public boolean acceptsURL(String url) {
        return url != null && url.startsWith("jdbc:fake:");
    }

    @Override public Connection connect(String url, Properties info) throws SQLException {
        if (!acceptsURL(url)) return null;
        if (url.endsWith(":fail")) {
            throw new SQLException("synthetic driver error with synthetic-secret", "08001");
        }
        return proxy(Connection.class, (method, args) -> switch (method) {
            case "getMetaData" -> metadata();
            case "createStatement" -> statement();
            case "isClosed" -> false;
            case "getAutoCommit" -> true;
            case "isReadOnly" -> true;
            default -> null;
        });
    }

    private Statement statement() {
        return proxy(Statement.class, (method, args) -> switch (method) {
            case "executeQuery" -> rows(String.valueOf(args[0]).contains("MANY"));
            case "getMaxRows" -> 0;
            default -> null;
        });
    }

    private ResultSet rows(boolean many) {
        String[][] values = many
            ? new String[][] {{"000123", "Synthetic User", "Test Department", "user@example.invalid"},
                              {"000124", "Second User", "Test Department", "second@example.invalid"}}
            : new String[][] {{"000123", "Synthetic User", "Test Department", "user@example.invalid"}};
        int[] index = {-1};
        return proxy(ResultSet.class, (method, args) -> switch (method) {
            case "getMetaData" -> resultMetadata();
            case "next" -> ++index[0] < values.length;
            case "getString" -> values[index[0]][((Integer) args[0]) - 1];
            case "wasNull" -> false;
            default -> null;
        });
    }

    private DatabaseMetaData metadata() {
        return proxy(DatabaseMetaData.class, (method, args) -> switch (method) {
            case "getDatabaseProductName" -> "Synthetic JDBC";
            case "getDatabaseProductVersion" -> "1.0";
            case "getDriverVersion" -> "1.0-test";
            default -> null;
        });
    }

    private ResultSetMetaData resultMetadata() {
        String[] columns = {"EMP_ID", "EMP_NAME", "DEPT_NAME", "EMAIL"};
        return proxy(ResultSetMetaData.class, (method, args) -> switch (method) {
            case "getColumnCount" -> columns.length;
            case "getColumnLabel" -> columns[((Integer) args[0]) - 1];
            case "getColumnTypeName" -> "VARCHAR";
            default -> null;
        });
    }

    @SuppressWarnings("unchecked")
    private static <T> T proxy(Class<T> type, Invocation invocation) {
        InvocationHandler handler = (Object proxy, Method method, Object[] args) -> {
            Object value = invocation.call(method.getName(), args);
            if (value != null || !method.getReturnType().isPrimitive()) return value;
            if (method.getReturnType() == boolean.class) return false;
            if (method.getReturnType() == int.class) return 0;
            if (method.getReturnType() == long.class) return 0L;
            return null;
        };
        return (T) Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[] {type}, handler);
    }

    @Override public DriverPropertyInfo[] getPropertyInfo(String url, Properties info) {
        return new DriverPropertyInfo[0];
    }
    @Override public int getMajorVersion() { return 1; }
    @Override public int getMinorVersion() { return 0; }
    @Override public boolean jdbcCompliant() { return false; }
    @Override public Logger getParentLogger() throws SQLFeatureNotSupportedException {
        throw new SQLFeatureNotSupportedException();
    }

    @FunctionalInterface
    private interface Invocation {
        Object call(String method, Object[] args) throws SQLException;
    }
}
